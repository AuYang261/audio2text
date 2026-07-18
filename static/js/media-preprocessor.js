(function (root, factory) {
  const api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  if (root) root.MediaPreprocessor = api;
})(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';

  const VIDEO_EXTENSIONS = ['.mp4', '.mov', '.m4v', '.mkv', '.webm', '.avi'];
  const TARGET_BITRATE = 32000;
  const CONTAINER_OVERHEAD_RATIO = 1.01;
  const MIN_SAVING_RATIO = 0.1;
  const CORE_VERSION = '0.12.10';
  const CORE_BASE_URL = `https://cdn.jsdelivr.net/npm/@ffmpeg/core@${CORE_VERSION}/dist/umd`;
  let wrapperLoadPromise = null;

  class UserCancelledError extends Error {
    constructor(message = '任务已终止') {
      super(message);
      this.name = 'UserCancelledError';
      this.userCancelled = true;
    }
  }

  function createOperation() {
    return {
      id: `${Date.now()}-${Math.random().toString(16).slice(2)}`,
      phase: 'preprocessing',
      userCancelled: false,
      taskId: '',
      controllers: new Set(),
      xhrs: new Set(),
      ffmpeg: null,
    };
  }

  async function cancelOperation(operation, cancelServerTask) {
    if (!operation) return;
    operation.userCancelled = true;
    operation.phase = 'cancelled';
    for (const controller of operation.controllers || []) controller.abort();
    if (operation.ffmpeg) {
      try { operation.ffmpeg.terminate(); } catch (_error) { /* already stopped */ }
    }
    for (const xhr of operation.xhrs || []) {
      try { xhr.abort(); } catch (_error) { /* already stopped */ }
    }
    if (operation.taskId && cancelServerTask) {
      try {
        const request = cancelServerTask(operation.taskId);
        request?.catch?.(() => {});
      } catch (_error) { /* best effort */ }
    }
  }

  function extensionOf(filename) {
    const match = String(filename || '').toLowerCase().match(/\.[^.]+$/);
    return match ? match[0] : '';
  }

  function isVideoFile(file) {
    return String(file?.type || '').toLowerCase().startsWith('video/')
      || VIDEO_EXTENSIONS.includes(extensionOf(file?.name));
  }

  function estimateOpusSize(durationSeconds) {
    const duration = Math.max(0, Number(durationSeconds) || 0);
    return Math.ceil(duration * TARGET_BITRATE / 8 * CONTAINER_OVERHEAD_RATIO);
  }

  function shouldPreprocessAudio(file, durationSeconds) {
    if (!file || !Number.isFinite(Number(durationSeconds)) || Number(durationSeconds) <= 0) return false;
    return estimateOpusSize(durationSeconds) <= Number(file.size || 0) * (1 - MIN_SAVING_RATIO);
  }

  function outputFilename(filename) {
    const value = String(filename || 'audio');
    const base = value.replace(/\.[^.]+$/, '') || 'audio';
    return `${base}.ogg`;
  }

  function buildFFmpegArgs(inputName, outputName) {
    return [
      '-i', inputName,
      '-map', '0:a:0',
      '-vn',
      '-ac', '1',
      '-ar', '16000',
      '-c:a', 'libopus',
      '-b:a', '32k',
      '-vbr', 'on',
      outputName,
    ];
  }

  function throwIfCancelled(operation) {
    if (operation?.userCancelled) throw new UserCancelledError();
  }

  function getMediaDuration(file, operation) {
    return new Promise((resolve, reject) => {
      const media = document.createElement(isVideoFile(file) ? 'video' : 'audio');
      const url = URL.createObjectURL(file);
      const controller = new AbortController();
      operation?.controllers.add(controller);
      const cleanup = () => {
        operation?.controllers.delete(controller);
        media.removeAttribute('src');
        media.load();
        URL.revokeObjectURL(url);
      };
      controller.signal.addEventListener('abort', () => {
        cleanup();
        reject(new UserCancelledError());
      }, { once: true });
      media.preload = 'metadata';
      media.onloadedmetadata = () => {
        const duration = Number(media.duration);
        cleanup();
        Number.isFinite(duration) && duration > 0
          ? resolve(duration)
          : reject(new Error('无法读取媒体时长'));
      };
      media.onerror = () => {
        cleanup();
        reject(new Error('浏览器无法解析此媒体文件'));
      };
      media.src = url;
    });
  }

  function loadWrapper(wrapperURL) {
    if (globalThis.FFmpegWASM?.FFmpeg) return Promise.resolve();
    if (wrapperLoadPromise) return wrapperLoadPromise;
    wrapperLoadPromise = new Promise((resolve, reject) => {
      const script = document.createElement('script');
      script.src = wrapperURL;
      script.async = true;
      script.onload = () => globalThis.FFmpegWASM?.FFmpeg
        ? resolve()
        : reject(new Error('FFmpeg WASM 包装器加载异常'));
      script.onerror = () => reject(new Error('FFmpeg WASM 包装器加载失败'));
      document.head.appendChild(script);
    }).catch((error) => {
      wrapperLoadPromise = null;
      throw error;
    });
    return wrapperLoadPromise;
  }

  async function fetchAsBlobURL(url, mimeType, operation) {
    const controller = new AbortController();
    operation.controllers.add(controller);
    try {
      const response = await fetch(url, { signal: controller.signal, mode: 'cors' });
      if (!response.ok) throw new Error(`CDN 下载失败，HTTP ${response.status}`);
      const bytes = await response.arrayBuffer();
      throwIfCancelled(operation);
      return URL.createObjectURL(new Blob([bytes], { type: mimeType }));
    } finally {
      operation.controllers.delete(controller);
    }
  }

  async function preprocessFile(file, options) {
    const operation = options.operation;
    const report = options.onProgress || (() => {});
    const wrapperURL = options.wrapperURL;
    const video = isVideoFile(file);
    throwIfCancelled(operation);

    if (!video) {
      report(0, '正在分析音频…');
      const duration = await getMediaDuration(file, operation);
      throwIfCancelled(operation);
      if (!shouldPreprocessAudio(file, duration)) {
        return { file, usedProcessed: false, savingRatio: 0, skipped: true };
      }
    }

    report(1, '正在加载音频压缩组件…');
    await loadWrapper(wrapperURL);
    throwIfCancelled(operation);
    report(3, '正在从 CDN 下载 FFmpeg 核心…');

    const [coreURL, wasmURL] = await Promise.all([
      fetchAsBlobURL(`${CORE_BASE_URL}/ffmpeg-core.js`, 'text/javascript', operation),
      fetchAsBlobURL(`${CORE_BASE_URL}/ffmpeg-core.wasm`, 'application/wasm', operation),
    ]);
    const ffmpeg = new globalThis.FFmpegWASM.FFmpeg();
    operation.ffmpeg = ffmpeg;
    const loadController = new AbortController();
    operation.controllers.add(loadController);
    const progressHandler = ({ progress }) => {
      report(10 + Math.round(Math.max(0, Math.min(1, progress || 0)) * 90), '正在压缩媒体…');
    };
    ffmpeg.on('progress', progressHandler);

    const inputName = `input${extensionOf(file.name) || '.bin'}`;
    const outputName = 'output.ogg';
    let execController = null;
    try {
      await ffmpeg.load({ coreURL, wasmURL }, { signal: loadController.signal });
      operation.controllers.delete(loadController);
      throwIfCancelled(operation);
      await ffmpeg.writeFile(inputName, new Uint8Array(await file.arrayBuffer()));
      execController = new AbortController();
      operation.controllers.add(execController);
      const exitCode = await ffmpeg.exec(buildFFmpegArgs(inputName, outputName), -1, {
        signal: execController.signal,
      });
      operation.controllers.delete(execController);
      throwIfCancelled(operation);
      if (exitCode !== 0) throw new Error(`FFmpeg 转码失败，退出码 ${exitCode}`);
      const output = await ffmpeg.readFile(outputName);
      const processed = new File([output], outputFilename(file.name), { type: 'audio/ogg' });
      return { ...selectUploadFile(file, processed), skipped: false };
    } catch (error) {
      if (operation.userCancelled || error?.name === 'AbortError') throw new UserCancelledError();
      throw error;
    } finally {
      operation.controllers.delete(loadController);
      if (execController) operation.controllers.delete(execController);
      try { ffmpeg.off('progress', progressHandler); } catch (_error) { /* no-op */ }
      try { ffmpeg.terminate(); } catch (_error) { /* no-op */ }
      operation.ffmpeg = null;
      URL.revokeObjectURL(coreURL);
      URL.revokeObjectURL(wasmURL);
    }
  }

  function selectUploadFile(original, processed) {
    if (!original || !processed || !Number(original.size)) {
      return { file: original, usedProcessed: false, savingRatio: 0 };
    }
    const savingRatio = (Number(original.size) - Number(processed.size)) / Number(original.size);
    if (savingRatio + Number.EPSILON < MIN_SAVING_RATIO) {
      return { file: original, usedProcessed: false, savingRatio: 0 };
    }
    return { file: processed, usedProcessed: true, savingRatio };
  }

  return {
    CONTAINER_OVERHEAD_RATIO,
    MIN_SAVING_RATIO,
    TARGET_BITRATE,
    VIDEO_EXTENSIONS,
    UserCancelledError,
    buildFFmpegArgs,
    cancelOperation,
    createOperation,
    estimateOpusSize,
    isVideoFile,
    outputFilename,
    preprocessFile,
    selectUploadFile,
    shouldPreprocessAudio,
  };
});
