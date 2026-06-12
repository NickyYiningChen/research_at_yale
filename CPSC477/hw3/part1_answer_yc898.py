import torch
import torch.nn as nn
import torch.nn.functional as F
import torch.optim as optim
from torch import Tensor
from typing import Tuple, List

import random
import math
import os
import time
import json
import numpy as np

import torch
import sys

DEVICE = torch.device(f"cuda:{sys.argv[1]}" if torch.cuda.is_available() else "cpu")

def explain_look_ahead_mask():
    # STUDENT TODO 1A
    explain = "The function of lookahead mask is to mask out the future tokens. The intuition behind it is that when generating a new word, we only use the information from the previous tokens instead of the future ones. So this function aims on masking these future tokens out."
    return explain

def scaled_dot_product_attention(q, k, v, mask=None):
    # STUDENT TODO 1B
    d_k = q.size(-1)
    attention_logits = torch.matmul(q,k.transpose(-2,-1))
    attention_logits = attention_logits/math.sqrt(d_k)
    # setting the mask entries to -inf
    if mask is not None:
      attention_logits +=  mask
    att = F.softmax(attention_logits, dim=-1)
    x = torch.matmul(att, v)
    return x, att


class MultiHeadAttention(nn.Module):
    def __init__(self, d_model, n_heads):
        super().__init__()

        assert d_model % n_heads == 0
        self.d_model = d_model
        self.n_heads = n_heads
        self.depth = d_model // n_heads

        self.wk = nn.Linear(d_model, d_model)
        self.wv = nn.Linear(d_model, d_model)
        self.wq = nn.Linear(d_model, d_model)

        self.fc = nn.Linear(d_model, d_model)

    def split_heads(self, x):
        # STUDENT TODO 1C
        x = x.view(x.size(0),-1,self.n_heads,self.depth).transpose(1,2)
        return x
        

    def merge_heads(self, x):
        # STUDENT TODO 1D
        x = x.transpose(1,2).contiguous().view(x.size(0),-1,self.d_model)
        return x

    def forward(self, q, k, v, masks):
        k = self.wk(k)
        v = self.wv(v)
        q = self.wq(q)
        k = self.split_heads(k)
        v = self.split_heads(v)
        q = self.split_heads(q)
        attn, attn_weights = scaled_dot_product_attention(q, k, v, masks)
        attn = self.merge_heads(attn)
        out = self.fc(attn)
        return out, attn_weights


class EncoderLayer(nn.Module):
    def __init__(self, num_heads, d_model, d_ff, dropout):
        super().__init__()
        assert d_model % num_heads == 0
        self.mha = MultiHeadAttention(d_model, num_heads)
        self.mha_dropout = nn.Dropout(dropout)
        self.layer_norm1 = nn.LayerNorm(d_model)

        self.ff = nn.Sequential(
            nn.Linear(d_model, d_ff), nn.ReLU(), nn.Linear(d_ff, d_model)
        )
        self.ff_dropout = nn.Dropout(dropout)
        self.layer_norm2 = nn.LayerNorm(d_model)
        self.d_model = d_model

    def forward(self, x, padding_mask):
        # x: (batch_size, seq_len, d_model)
        identity = x
        x, _ = self.mha(x, x, x, padding_mask)
        x = self.mha_dropout(x)
        x += identity
        x = self.layer_norm1(x)

        # STUDENT TODO 1E
        identity = x
        x = self.ff(x)
        x = self.ff_dropout(x)
        x += identity
        x = self.layer_norm2(x)
        return x


class DecoderLayer(nn.Module):
    def __init__(self, num_heads, d_model, d_ff, dropout):
        super().__init__()
        assert d_model % num_heads == 0
        self.masked_mha = MultiHeadAttention(d_model, num_heads)
        self.masked_mha_dropout = nn.Dropout(dropout)
        self.layer_norm1 = nn.LayerNorm(d_model)
        self.mha = MultiHeadAttention(d_model, num_heads)
        self.mha_dropout = nn.Dropout(dropout)
        self.layer_norm2 = nn.LayerNorm(d_model)
        self.ff = nn.Sequential(
            nn.Linear(d_model, d_ff), nn.ReLU(), nn.Linear(d_ff, d_model)
        )
        self.ff_dropout = nn.Dropout(dropout)
        self.layer_norm3 = nn.LayerNorm(d_model)
        self.d_model = d_model

    def forward(self, x, enc_output, lookahead_mask, padding_mask):
        # x: (batch_size, seq_len, d_model)
        # STUDENT TODO 1F
        identity = x
        att1, _ = self.masked_mha(x, x, x, lookahead_mask)
        att1 = self.masked_mha_dropout(att1)
        att1 += identity
        output1 = self.layer_norm1(att1)

        identity = output1
        att2, _ = self.mha(output1, enc_output, enc_output, padding_mask)
        att2 = self.mha_dropout(att2)
        att2 += identity
        output2 = self.layer_norm2(att2)

        identity = output2
        att3 = self.ff(output2)
        att3 = self.ff_dropout(att3)
        att3 += identity
        x = self.layer_norm3(att3)
        return x