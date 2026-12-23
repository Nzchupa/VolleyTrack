"""PARSeq, the network that reads jersey numbers (SPEC §5.5a, D52).

Bautista & Atienza, ECCV 2022; code and weights Apache-2.0. Only the parts needed to read one
short number are written down here in plain PyTorch, so that nothing has to be installed
besides torch. Module names follow the published weights.
DE: PARSeq, das Netz, das Rückennummern liest (Code und Gewichte Apache-2.0). Hier steht nur,
was für eine kurze Zahl nötig ist, in reinem PyTorch, damit außer torch nichts installiert
werden muss. Die Modulnamen folgen den veröffentlichten Gewichten.
"""

from __future__ import annotations

import torch
from torch import nn
from torch.nn import functional as F

from volleytrack.cv.jersey import BEGIN, CHARACTERS, INPUT_HW, MAX_DIGITS

# Size of the published network (DE: Größe des veröffentlichten Netzes).
PATCH_HW = (4, 8)
DIM = 384
DEPTH = 12
ENCODER_HEADS = 6
DECODER_HEADS = 12
MAX_CHARS = 25


class _Attention(nn.Module):
    def __init__(self) -> None:
        super().__init__()
        self.qkv = nn.Linear(DIM, 3 * DIM)
        self.proj = nn.Linear(DIM, DIM)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        n, length, _ = x.shape
        parts = self.qkv(x).reshape(n, length, 3, ENCODER_HEADS, DIM // ENCODER_HEADS)
        q, k, v = parts.permute(2, 0, 3, 1, 4)
        out = F.scaled_dot_product_attention(q, k, v)
        return self.proj(out.transpose(1, 2).reshape(n, length, DIM))


class _Block(nn.Module):
    def __init__(self) -> None:
        super().__init__()
        self.norm1 = nn.LayerNorm(DIM, eps=1e-6)
        self.attn = _Attention()
        self.norm2 = nn.LayerNorm(DIM, eps=1e-6)
        self.mlp = nn.ModuleDict({"fc1": nn.Linear(DIM, 4 * DIM), "fc2": nn.Linear(4 * DIM, DIM)})

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        x = x + self.attn(self.norm1(x))
        return x + self.mlp["fc2"](F.gelu(self.mlp["fc1"](self.norm2(x))))


class _Encoder(nn.Module):
    def __init__(self) -> None:
        super().__init__()
        patches = (INPUT_HW[0] // PATCH_HW[0]) * (INPUT_HW[1] // PATCH_HW[1])
        self.patch_embed = nn.ModuleDict({"proj": nn.Conv2d(3, DIM, PATCH_HW, PATCH_HW)})
        self.pos_embed = nn.Parameter(torch.zeros(1, patches, DIM))
        self.blocks = nn.ModuleList(_Block() for _ in range(DEPTH))
        self.norm = nn.LayerNorm(DIM, eps=1e-6)

    def forward(self, images: torch.Tensor) -> torch.Tensor:
        x = self.patch_embed["proj"](images).flatten(2).transpose(1, 2) + self.pos_embed
        for block in self.blocks:
            x = block(x)
        return self.norm(x)


class _DecoderLayer(nn.Module):
    def __init__(self) -> None:
        super().__init__()
        self.self_attn = nn.MultiheadAttention(DIM, DECODER_HEADS, batch_first=True)
        self.cross_attn = nn.MultiheadAttention(DIM, DECODER_HEADS, batch_first=True)
        self.linear1 = nn.Linear(DIM, 4 * DIM)
        self.linear2 = nn.Linear(4 * DIM, DIM)
        self.norm1 = nn.LayerNorm(DIM)
        self.norm2 = nn.LayerNorm(DIM)
        self.norm_q = nn.LayerNorm(DIM)
        self.norm_c = nn.LayerNorm(DIM)

    def forward(self, query: torch.Tensor, text: torch.Tensor, image: torch.Tensor) -> torch.Tensor:
        text = self.norm_c(text)
        x = query + self.self_attn(self.norm_q(query), text, text, need_weights=False)[0]
        x = x + self.cross_attn(self.norm1(x), image, image, need_weights=False)[0]
        return x + self.linear2(F.gelu(self.linear1(self.norm2(x))))


class NumberNet(nn.Module):
    """PARSeq, left to right, stopped after two characters and the end mark.

    DE: PARSeq von links nach rechts, Abbruch nach zwei Zeichen und der Endmarke.
    """

    def __init__(self) -> None:
        super().__init__()
        self.encoder = _Encoder()
        self.decoder = nn.ModuleDict(
            {"layers": nn.ModuleList([_DecoderLayer()]), "norm": nn.LayerNorm(DIM)}
        )
        self.head = nn.Linear(DIM, CHARACTERS + 1)
        self.text_embed = nn.ModuleDict({"embedding": nn.Embedding(CHARACTERS + 3, DIM)})
        self.pos_queries = nn.Parameter(torch.zeros(1, MAX_CHARS + 1, DIM))

    def _embed(self, tokens: torch.Tensor) -> torch.Tensor:
        return DIM**0.5 * self.text_embed["embedding"](tokens)

    def forward(self, images: torch.Tensor) -> tuple[torch.Tensor, torch.Tensor]:
        """Tokens and their probabilities, (n, 3) each."""
        seen = self.encoder(images)
        text = self._embed(torch.full((len(images), 1), BEGIN, device=images.device))
        tokens, chances = [], []
        for step in range(MAX_DIGITS + 1):
            query = self.pos_queries[:, step : step + 1].expand(len(images), -1, -1)
            out = self.decoder["norm"](self.decoder["layers"][0](query, text, seen))
            chance, token = self.head(out).float().softmax(-1).max(-1)
            tokens.append(token)
            chances.append(chance)
            text = torch.cat([text, self.pos_queries[:, step : step + 1] + self._embed(token)], 1)
        return torch.cat(tokens, 1), torch.cat(chances, 1)
