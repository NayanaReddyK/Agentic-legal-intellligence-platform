"""BGE sentence embeddings using the model's configured CLS pooling.

This avoids importing sentence-transformers (which imports scikit-learn in the
current environment) while keeping the same BGE-small model and normalized
CLS vectors used by the existing statute index.
"""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np
import torch
from transformers import AutoModel, AutoTokenizer


class BGEEncoder:
    def __init__(self, model_name: str = "BAAI/bge-small-en-v1.5") -> None:
        self.device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
        # The project already stores BGE in the local Hugging Face cache. Avoid
        # network checks on every load; the corpus ingestion must work offline.
        self.tokenizer = AutoTokenizer.from_pretrained(
            model_name, local_files_only=True
        )
        self.model = AutoModel.from_pretrained(
            model_name, local_files_only=True
        ).to(self.device)
        self.model.eval()
        self.dimension = int(self.model.config.hidden_size)

    @torch.inference_mode()
    def encode(
        self,
        sentences: Sequence[str],
        *,
        batch_size: int = 32,
        normalize_embeddings: bool = True,
        show_progress_bar: bool = False,
    ) -> np.ndarray:
        if not sentences:
            return np.empty((0, self.dimension), dtype=np.float32)

        starts = range(0, len(sentences), batch_size)
        if show_progress_bar:
            from tqdm.auto import tqdm

            starts = tqdm(starts, total=(len(sentences) + batch_size - 1) // batch_size)

        vectors: list[np.ndarray] = []
        for start in starts:
            batch = sentences[start : start + batch_size]
            tokens = self.tokenizer(
                list(batch),
                padding=True,
                truncation=True,
                max_length=512,
                return_tensors="pt",
            ).to(self.device)
            # BAAI/bge-small-en-v1.5 configures CLS pooling, followed by L2 normalization.
            vector = self.model(**tokens).last_hidden_state[:, 0]
            if normalize_embeddings:
                vector = torch.nn.functional.normalize(vector, p=2, dim=1)
            vectors.append(vector.cpu().numpy().astype(np.float32, copy=False))
        return np.concatenate(vectors, axis=0)
