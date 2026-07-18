const test = require('node:test');
const assert = require('node:assert/strict');

const {
  VIDEO_EXTENSIONS,
  UserCancelledError,
  buildFFmpegArgs,
  cancelOperation,
  createOperation,
  estimateOpusSize,
  isVideoFile,
  outputFilename,
  shouldPreprocessAudio,
  selectUploadFile,
} = require('../../static/js/media-preprocessor.js');

test('recognizes video by MIME type or supported extension', () => {
  assert.equal(isVideoFile({ type: 'video/mp4', name: 'clip.bin' }), true);
  assert.equal(isVideoFile({ type: '', name: 'meeting.MKV' }), true);
  assert.equal(isVideoFile({ type: 'audio/mpeg', name: 'meeting.mp3' }), false);
  assert.deepEqual(VIDEO_EXTENSIONS, ['.mp4', '.mov', '.m4v', '.mkv', '.webm', '.avi']);
});

test('estimates 32 kbps Opus size with one percent container overhead', () => {
  assert.equal(estimateOpusSize(100), 404000);
});

test('preprocesses audio only when estimated saving is at least ten percent', () => {
  assert.equal(shouldPreprocessAudio({ size: 500000 }, 100), true);
  assert.equal(shouldPreprocessAudio({ size: 448888 }, 100), false);
});

test('uses ogg extension for processed output', () => {
  assert.equal(outputFilename('interview.final.mp4'), 'interview.final.ogg');
  assert.equal(outputFilename('recording'), 'recording.ogg');
});

test('ffmpeg extracts the first audio track as mono 16 kHz 32 kbps Opus', () => {
  assert.deepEqual(buildFFmpegArgs('input.mp4', 'output.ogg'), [
    '-i', 'input.mp4', '-map', '0:a:0', '-vn', '-ac', '1', '-ar', '16000',
    '-c:a', 'libopus', '-b:a', '32k', '-vbr', 'on', 'output.ogg',
  ]);
});

test('keeps original file when actual output saves less than ten percent', () => {
  const original = { size: 1000, name: 'input.wav' };
  const processed = { size: 901, name: 'input.ogg' };
  assert.deepEqual(selectUploadFile(original, processed), {
    file: original,
    usedProcessed: false,
    savingRatio: 0,
  });
});

test('uses processed file when actual output saves at least ten percent', () => {
  const original = { size: 1000, name: 'input.wav' };
  const processed = { size: 900, name: 'input.ogg' };
  assert.deepEqual(selectUploadFile(original, processed), {
    file: processed,
    usedProcessed: true,
    savingRatio: 0.1,
  });
});

test('distinguishes user cancellation from technical preprocessing failure', () => {
  const error = new UserCancelledError();
  assert.equal(error.name, 'UserCancelledError');
  assert.equal(error.userCancelled, true);
});

test('one cancellation stops fetches, ffmpeg, uploads, and server task', async () => {
  let ffmpegTerminated = 0;
  let xhrAborted = 0;
  const canceledTasks = [];
  const operation = createOperation();
  const controller = new AbortController();
  operation.controllers.add(controller);
  operation.ffmpeg = { terminate: () => { ffmpegTerminated += 1; } };
  operation.xhrs.add({ abort: () => { xhrAborted += 1; } });
  operation.taskId = 'task-123';

  await cancelOperation(operation, async (taskId) => canceledTasks.push(taskId));

  assert.equal(operation.userCancelled, true);
  assert.equal(controller.signal.aborted, true);
  assert.equal(ffmpegTerminated, 1);
  assert.equal(xhrAborted, 1);
  assert.deepEqual(canceledTasks, ['task-123']);
});

test('cancellation remains successful if server notification fails', async () => {
  const operation = createOperation();
  operation.taskId = 'task-456';
  await assert.doesNotReject(() => cancelOperation(operation, async () => {
    throw new Error('offline');
  }));
  assert.equal(operation.userCancelled, true);
});
