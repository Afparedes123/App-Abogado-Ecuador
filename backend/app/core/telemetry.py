import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Dict, Iterator


@dataclass
class CaseTelemetry:
    """Registra latencia por etapa, modelo usado y consumo de tokens por caso analizado."""

    stage_timings_ms: Dict[str, float] = field(default_factory=dict)
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cache_hits: int = 0
    cache_misses: int = 0
    provider_mode: str = "fallback"
    model_used: str = ""
    thinking_level_used: str = ""

    @property
    def total_tokens(self) -> int:
        return self.prompt_tokens + self.completion_tokens

    @property
    def total_latency_ms(self) -> float:
        return round(sum(self.stage_timings_ms.values()), 2)

    @contextmanager
    def track_stage(self, stage_name: str) -> Iterator[None]:
        start = time.perf_counter()
        try:
            yield
        finally:
            elapsed_ms = (time.perf_counter() - start) * 1000.0
            self.stage_timings_ms[stage_name] = round(
                self.stage_timings_ms.get(stage_name, 0.0) + elapsed_ms, 2
            )

    def add_tokens(self, prompt: int = 0, completion: int = 0) -> None:
        self.prompt_tokens += max(0, int(prompt))
        self.completion_tokens += max(0, int(completion))

    def to_dict(self) -> Dict[str, object]:
        return {
            "stage_timings_ms": dict(self.stage_timings_ms),
            "total_latency_ms": self.total_latency_ms,
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "total_tokens": self.total_tokens,
            "cache_hits": self.cache_hits,
            "cache_misses": self.cache_misses,
            "provider_mode": self.provider_mode,
            "model_used": self.model_used,
            "thinking_level_used": self.thinking_level_used,
        }
