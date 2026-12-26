"""The detectors' attention without the work that is the same for every text (NFR-002, D-58).

GLiNER2 and OpenMed are DeBERTa-v3 models: each layer compares every word with every other word and
with a table of 512 relative positions. The library multiplies that table by the layer's weights
again for every call, although neither ever changes once a model is loaded: a third of GLiNER2's
time on a short line, half of OpenMed's. Here each layer keeps the result of its first call and
reads only the positions a text of that length can have. The sums are the library's own, term for
term; scores agree to about five decimals (tests/test_attention.py).

Holds weights only, never text.
"""

from __future__ import annotations

import math

import torch

try:
    from transformers.models.deberta_v2.modeling_deberta_v2 import DisentangledSelfAttention
except ImportError:                              # the rules engine alone runs without the model libraries
    DisentangledSelfAttention = None

_KEPT = "_clinicsafeai_positions"
_library_forward = None if DisentangledSelfAttention is None else DisentangledSelfAttention.forward


def keep_positions() -> None:
    """Every DeBERTa model of this process uses `_forward` from now on. Calling it again changes nothing."""
    if DisentangledSelfAttention is not None:
        DisentangledSelfAttention.forward = _forward


def _forward(self, hidden_states, attention_mask, output_attentions=False, query_states=None, relative_pos=None,
             rel_embeddings=None):
    """`DisentangledSelfAttention.forward` for one text at a time; anything else is the library's."""
    if (self.training or torch.is_grad_enabled() or output_attentions or query_states is not None
            or relative_pos is None or hidden_states.size(0) != 1 or not self.relative_attention
            or not self.share_att_key or set(self.pos_att_type) != {"c2p", "p2c"} or not bool(attention_mask.all())):
        return _library_forward(self, hidden_states, attention_mask, output_attentions, query_states, relative_pos,
                                rel_embeddings)
    length, heads, size = hidden_states.size(1), self.num_attention_heads, self.attention_head_size

    def split(projected: torch.Tensor) -> torch.Tensor:
        return projected.view(length, heads, size).transpose(0, 1)          # heads, words, size

    query, key = split(self.query_proj(hidden_states)), split(self.key_proj(hidden_states))
    value = split(self.value_proj(hidden_states))
    position_query, position_key = _positions(self, rel_embeddings)
    low, high, to_key, to_query = _places(relative_pos, self.pos_ebd_size)
    shape = (heads, length, length)
    scores = torch.bmm(query, key.transpose(1, 2))
    scores += torch.bmm(query, position_key[:, :, low:high]).gather(2, to_key.expand(shape))
    scores += torch.bmm(key, position_query[:, :, low:high]).gather(2, to_query.expand(shape)).transpose(1, 2)
    scores *= 1 / math.sqrt(3 * size)                                       # words, and positions both ways
    mixed = torch.bmm(torch.softmax(scores, dim=-1), value)
    return mixed.transpose(0, 1).reshape(1, length, heads * size), None


def _positions(layer, rel_embeddings: torch.Tensor) -> tuple[torch.Tensor, torch.Tensor]:
    """The position table times the layer's query and key weights: heads, size, positions."""
    kept = getattr(layer, _KEPT, None)
    if kept is None:
        count = 2 * layer.pos_ebd_size
        kept = tuple(projection(rel_embeddings[:count]).view(count, layer.num_attention_heads, layer.attention_head_size)
                     .permute(1, 2, 0).contiguous() for projection in (layer.query_proj, layer.key_proj))
        setattr(layer, _KEPT, kept)
    return kept


def _places(relative_pos: torch.Tensor, span: int) -> tuple[int, int, torch.Tensor, torch.Tensor]:
    """
    Which positions of the table a text needs, and where in them each pair of words looks. Worked out
    by the first layer and kept on the tensor all layers of one call share.

    Returns:
        tuple: first and last position needed, and the places from word to position and back.
    """
    kept = getattr(relative_pos, _KEPT, None)
    if kept is None:
        distance = relative_pos.reshape(relative_pos.shape[-2:]).long()
        furthest = int(distance[-1, 0])                                     # the last word looking at the first
        low, high = max(0, span - furthest), min(2 * span, span + furthest + 1)
        kept = (low, high, (distance + span).clamp(0, 2 * span - 1) - low, (span - distance).clamp(0, 2 * span - 1) - low)
        setattr(relative_pos, _KEPT, kept)
    return kept
