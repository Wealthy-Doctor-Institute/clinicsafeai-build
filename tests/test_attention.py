"""The detectors' attention with its constant part kept (deid/attention.py, NFR-002, D-58): the same
numbers as the library's own, on a small model of the same kind with random weights."""

import pytest
import torch
from transformers import DebertaV2Config, DebertaV2Model
from transformers.models.deberta_v2.modeling_deberta_v2 import DisentangledSelfAttention

from deid import attention

WORDS = 300


@pytest.fixture()
def model():
    torch.manual_seed(5)
    config = DebertaV2Config(vocab_size=WORDS, hidden_size=48, num_hidden_layers=3, num_attention_heads=4,
                             intermediate_size=64, relative_attention=True, position_buckets=32, max_relative_positions=-1,
                             max_position_embeddings=128, position_biased_input=False, pos_att_type=["p2c", "c2p"],
                             share_att_key=True, norm_rel_ebd="layer_norm", type_vocab_size=0)
    library = DisentangledSelfAttention.forward
    yield DebertaV2Model(config).eval()
    DisentangledSelfAttention.forward = library


def read(model, ids: torch.Tensor, mask: torch.Tensor | None = None) -> torch.Tensor:
    with torch.inference_mode():
        return model(input_ids=ids, attention_mask=torch.ones_like(ids) if mask is None else mask).last_hidden_state


def texts() -> list[torch.Tensor]:
    # shorter and longer than the 32 exact positions, and past the 128 the model counts to
    return [torch.randint(1, WORDS, (1, length)) for length in (1, 2, 7, 31, 32, 33, 90, 127, 200)]


def test_nfr_002_d58_the_numbers_are_the_librarys_own_for_texts_of_every_length(model):
    DisentangledSelfAttention.forward = attention._library_forward
    asked = texts()
    before = [read(model, ids) for ids in asked]
    attention.keep_positions()
    for _ in range(2):                                      # the first call keeps, the second reads what was kept
        for ids, expected in zip(asked, before):
            assert torch.allclose(read(model, ids), expected, atol=1e-5)


def test_d58_what_was_kept_holds_no_text(model):
    attention.keep_positions()
    layer = model.encoder.layer[0].attention.self
    read(model, texts()[4])
    kept = [t.clone() for t in getattr(layer, attention._KEPT)]
    read(model, texts()[6])
    assert all(torch.equal(a, b) for a, b in zip(kept, getattr(layer, attention._KEPT)))
    assert [tuple(t.shape) for t in kept] == [(4, 12, 64)] * 2          # heads, size, positions: weights only


def test_d58_padded_batches_and_training_take_the_librarys_own_way(model, monkeypatch):
    attention.keep_positions()
    calls = []
    library = attention._library_forward
    monkeypatch.setattr(attention, "_library_forward", lambda *a, **k: (calls.append(1), library(*a, **k))[1])
    ids = torch.randint(1, WORDS, (2, 9))
    mask = torch.ones_like(ids)
    mask[1, 5:] = 0
    read(model, ids, mask)
    assert len(calls) == 3                                  # one for each layer
    one = ids[1:]
    assert torch.allclose(read(model, one, mask[1:])[:, :5], read(model, one[:, :5]), atol=1e-5)
    model(input_ids=ids)                                    # outside inference: gradients are kept
    assert len(calls) == 9
