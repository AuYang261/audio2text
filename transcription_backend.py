import ctypes
import importlib
import importlib.util
import os
import platform
import sys
import threading
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import Callable, Optional


MetadataCallback = Callable[[dict], None]
SegmentCallback = Callable[[float, float, float, str], None]
CancellationCallback = Callable[[], bool]


@dataclass(frozen=True)
class BackendConfig:
    name: str
    model_size: str
    device: str
    compute_type: str

    @property
    def display_name(self) -> str:
        if self.name == "mlx":
            return "MLX Whisper（Apple GPU / Metal）"
        return "Faster-Whisper"

    @property
    def display_device(self) -> str:
        return "Apple GPU (Metal)" if self.name == "mlx" else self.device

    @property
    def display_compute_type(self) -> str:
        return "float16" if self.name == "mlx" else self.compute_type


_faster_model = None
_faster_model_key = None
_faster_model_lock = threading.Lock()
_mlx_transcription_lock = threading.Lock()
_windows_dll_directory_handles = []


def _is_apple_silicon() -> bool:
    return platform.system() == "Darwin" and platform.machine() == "arm64"


def _mlx_is_available() -> bool:
    return importlib.util.find_spec("mlx_whisper") is not None


def _configure_windows_nvidia_runtime() -> None:
    if os.name != "nt" or _windows_dll_directory_handles:
        return

    runtime_root = Path(sys.prefix) / "Lib" / "site-packages" / "nvidia"
    runtime_bins = [
        runtime_root / "cublas" / "bin",
        runtime_root / "cudnn" / "bin",
        runtime_root / "cuda_nvrtc" / "bin",
    ]
    existing_bins = [runtime_bin for runtime_bin in runtime_bins if runtime_bin.is_dir()]
    if not existing_bins:
        return

    current_path = os.environ.get("PATH", "")
    path_entries = current_path.split(os.pathsep)
    for runtime_bin in reversed(existing_bins):
        if str(runtime_bin) not in path_entries:
            current_path = str(runtime_bin) + os.pathsep + current_path
    os.environ["PATH"] = current_path

    if hasattr(os, "add_dll_directory"):
        for runtime_bin in existing_bins:
            _windows_dll_directory_handles.append(os.add_dll_directory(str(runtime_bin)))


def _load_first_shared_library(names: tuple[str, ...]) -> None:
    errors = []
    for name in names:
        try:
            ctypes.CDLL(name)
            return
        except OSError as exc:
            errors.append(f"{name}: {exc}")
    raise OSError("；".join(errors))


def _cuda_runtime_error() -> Optional[str]:
    if platform.system() == "Darwin":
        return "macOS 不支持 NVIDIA CUDA"

    _configure_windows_nvidia_runtime()
    try:
        import ctranslate2

        if ctranslate2.get_cuda_device_count() < 1:
            return "未检测到可用的 NVIDIA GPU"

        if os.name == "nt":
            ctypes.WinDLL("cublas64_12.dll")
            ctypes.WinDLL("cudnn64_9.dll")
        else:
            _load_first_shared_library(("libcublas.so.13", "libcublas.so.12"))
            ctypes.CDLL("libcudnn.so.9")
    except (ImportError, OSError, RuntimeError) as exc:
        return str(exc)
    return None


def _resolve_compute_type(device: str, requested: str) -> str:
    import ctranslate2

    supported = ctranslate2.get_supported_compute_types(device)
    compute_type = requested.strip().lower()
    if compute_type != "auto":
        if compute_type not in supported:
            available = ", ".join(sorted(supported))
            raise ValueError(
                f"{device} 不支持计算精度 {compute_type}；可用值：{available}"
            )
        return compute_type

    # auto 默认不做量化：优先选择原生/无损精度，int8 系列只作兜底。
    # Whisper 权重原生为 float16，故 CUDA 首选 float16 —— 此前的 int8_float16
    # 会量化权重，静默降低识别精度。
    preferences = (
        ("float16", "float32", "bfloat16", "int8_float16", "int8_float32")
        if device == "cuda"
        else ("float32", "int8_float32", "int8")
    )
    for candidate in preferences:
        if candidate in supported:
            return candidate
    raise RuntimeError(f"{device} 没有可用的计算精度")


def resolve_backend(
    requested: str,
    model_size: str,
    device: str,
    compute_type: str,
) -> BackendConfig:
    backend = requested.strip().lower()
    if backend == "auto":
        backend = "mlx" if _is_apple_silicon() and _mlx_is_available() else "faster-whisper"

    aliases = {"faster": "faster-whisper", "faster_whisper": "faster-whisper"}
    backend = aliases.get(backend, backend)
    if backend not in {"mlx", "faster-whisper"}:
        raise ValueError("WHISPER_BACKEND 必须是 auto、mlx 或 faster-whisper")
    if backend == "mlx" and not _is_apple_silicon():
        raise RuntimeError("MLX 后端仅支持 Apple Silicon Mac")
    if backend == "mlx" and not _mlx_is_available():
        raise RuntimeError("未安装 mlx-whisper，无法启用 MLX 后端")

    if backend == "mlx":
        return BackendConfig(
            name=backend,
            model_size=model_size,
            device="metal",
            compute_type="float16",
        )

    resolved_device = device.strip().lower()
    if resolved_device not in {"auto", "cuda", "cpu"}:
        raise ValueError("WHISPER_DEVICE 必须是 auto、cuda 或 cpu")

    cuda_error = None
    if resolved_device in {"auto", "cuda"}:
        cuda_error = _cuda_runtime_error()
    if resolved_device == "auto":
        resolved_device = "cuda" if cuda_error is None else "cpu"
    elif resolved_device == "cuda" and cuda_error is not None:
        raise RuntimeError(f"CUDA 不可用：{cuda_error}")

    resolved_compute_type = _resolve_compute_type(resolved_device, compute_type)

    return BackendConfig(
        name=backend,
        model_size=model_size,
        device=resolved_device,
        compute_type=resolved_compute_type,
    )


def _mlx_model_repo(model_size: str) -> str:
    if "/" in model_size or Path(model_size).exists():
        return model_size
    if model_size.endswith("-mlx"):
        return f"mlx-community/whisper-{model_size}"
    return f"mlx-community/whisper-{model_size}-mlx"


def _get_faster_model(config: BackendConfig):
    global _faster_model, _faster_model_key
    key = (config.model_size, config.device, config.compute_type)
    with _faster_model_lock:
        if _faster_model is None or _faster_model_key != key:
            from faster_whisper import WhisperModel

            _faster_model = WhisperModel(
                config.model_size,
                device=config.device,
                compute_type=config.compute_type,
            )
            _faster_model_key = key
        return _faster_model


def _format_timestamp(seconds: float) -> str:
    total = int(seconds)
    hours = total // 3600
    minutes = (total % 3600) // 60
    remaining_seconds = total % 60
    return f"{hours:02d}:{minutes:02d}:{remaining_seconds:02d}"


def _standardize_result(result: dict, language_probability: Optional[float] = None) -> dict:
    raw_segments = result.get("segments") or []
    duration = max((float(segment.get("end", 0.0)) for segment in raw_segments), default=0.0)
    segments = [
        (
            f"[{_format_timestamp(float(segment.get('start', 0.0)))} -> "
            f"{_format_timestamp(float(segment.get('end', 0.0)))}] "
            f"{str(segment.get('text', '')).strip()}"
        )
        for segment in raw_segments
        if str(segment.get("text", "")).strip()
    ]
    return {
        "language": result.get("language"),
        "language_probability": language_probability,
        "duration": duration,
        "duration_after_vad": duration,
        "text": str(result.get("text", "")).strip(),
        "segments": segments,
    }


def _transcribe_mlx(
    config: BackendConfig,
    audio_path: str,
    beam_size: int,
    language: Optional[str],
    initial_prompt: Optional[str],
    on_metadata: Optional[MetadataCallback],
    on_segment: Optional[SegmentCallback],
    is_canceled: Optional[CancellationCallback],
) -> dict:
    import mlx_whisper

    transcribe_module = importlib.import_module("mlx_whisper.transcribe")
    seconds_per_frame = transcribe_module.HOP_LENGTH / transcribe_module.SAMPLE_RATE

    class _ProgressBar:
        def __init__(self, total: int = 0, **_kwargs):
            self.total = max(0, int(total or 0))
            self.processed = 0
            if on_metadata and self.total > 0:
                duration = self.total * seconds_per_frame
                on_metadata(
                    {
                        "language": language or None,
                        "language_probability": None,
                        "duration": duration,
                        "duration_after_vad": duration,
                    }
                )

        def __enter__(self):
            return self

        def __exit__(self, _exc_type, _exc_value, _traceback):
            return False

        def update(self, frames: int) -> None:
            if is_canceled and is_canceled():
                raise RuntimeError("已终止")
            self.processed = min(self.total, self.processed + max(0, int(frames)))
            if on_segment and self.total > 0:
                on_segment(
                    0.0,
                    self.processed * seconds_per_frame,
                    self.total * seconds_per_frame,
                    "",
                )

    with _mlx_transcription_lock:
        original_tqdm = transcribe_module.tqdm
        transcribe_module.tqdm = SimpleNamespace(tqdm=_ProgressBar)
        try:
            result = mlx_whisper.transcribe(
                audio_path,
                path_or_hf_repo=_mlx_model_repo(config.model_size),
                verbose=None,
                # MLX Whisper does not implement beam search. best_of is used by
                # its temperature fallback path while the first pass stays greedy.
                best_of=max(1, beam_size),
                language=language or None,
                initial_prompt=initial_prompt or None,
                fp16=True,
            )
        finally:
            transcribe_module.tqdm = original_tqdm
    return _standardize_result(result)


def _transcribe_faster(
    config: BackendConfig,
    audio_path: str,
    beam_size: int,
    language: Optional[str],
    initial_prompt: Optional[str],
    on_metadata: Optional[MetadataCallback],
    on_segment: Optional[SegmentCallback],
    is_canceled: Optional[CancellationCallback],
) -> dict:
    model = _get_faster_model(config)
    raw_segments, info = model.transcribe(
        audio_path,
        beam_size=beam_size,
        language=language or None,
        initial_prompt=initial_prompt or None,
    )
    total_duration = float(info.duration_after_vad or info.duration or 0.0)
    metadata = {
        "language": info.language,
        "language_probability": info.language_probability,
        "duration": info.duration,
        "duration_after_vad": info.duration_after_vad,
    }
    if on_metadata:
        on_metadata(metadata)

    segments = []
    plain_parts = []
    for segment in raw_segments:
        if is_canceled and is_canceled():
            raise RuntimeError("已终止")
        text = segment.text.strip()
        if text:
            plain_parts.append(text)
            segments.append(
                f"[{_format_timestamp(segment.start)} -> {_format_timestamp(segment.end)}] {text}"
            )
        if on_segment:
            on_segment(segment.start, segment.end, total_duration, text)

    return {
        **metadata,
        "text": " ".join(plain_parts).strip(),
        "segments": segments,
    }


def transcribe_audio(
    config: BackendConfig,
    audio_path: str,
    beam_size: int,
    language: Optional[str],
    initial_prompt: Optional[str],
    on_metadata: Optional[MetadataCallback] = None,
    on_segment: Optional[SegmentCallback] = None,
    is_canceled: Optional[CancellationCallback] = None,
) -> dict:
    if is_canceled and is_canceled():
        raise RuntimeError("已终止")

    if config.name == "mlx":
        result = _transcribe_mlx(
            config,
            audio_path,
            beam_size,
            language,
            initial_prompt,
            on_metadata,
            on_segment,
            is_canceled,
        )
        if is_canceled and is_canceled():
            raise RuntimeError("已终止")
        if on_metadata:
            on_metadata(
                {
                    key: result.get(key)
                    for key in ("language", "language_probability", "duration", "duration_after_vad")
                }
            )
        if on_segment:
            total_duration = float(result.get("duration") or 0.0)
            on_segment(0.0, total_duration, total_duration, result.get("text", ""))
        return result

    return _transcribe_faster(
        config,
        audio_path,
        beam_size,
        language,
        initial_prompt,
        on_metadata,
        on_segment,
        is_canceled,
    )


def unload_backend(config: BackendConfig) -> bool:
    global _faster_model, _faster_model_key
    if config.name == "faster-whisper":
        with _faster_model_lock:
            was_loaded = _faster_model is not None
            _faster_model = None
            _faster_model_key = None
        return was_loaded

    try:
        import mlx.core as mx
        from mlx_whisper.transcribe import ModelHolder

        with _mlx_transcription_lock:
            was_loaded = ModelHolder.model is not None
            ModelHolder.model = None
            ModelHolder.model_path = None
            mx.clear_cache()
            return was_loaded
    except ImportError:
        return False
