import transformers
import datasets
import torch
import torch.nn as nn
import torch.nn.functional as F
import torch.optim as optim
from torch import Tensor
import heapq


from typing import Tuple, List

import random
import math
import os
import time
import json
import numpy as np
from collections import Counter
import sys

DEVICE = torch.device(f"cuda:{sys.argv[1]}" if torch.cuda.is_available() else "cpu")

def compute_loss(model, batch):
    """
    Args:
        model: the summarization model
        batch: a batch of data from the dataloader
    """
    # STUDENT TODO 2A
    input_ids = batch['input_ids']
    attention_mask = batch['attention_mask']
    target_input_ids = batch['target_input_ids']
    target_attention_mask = batch['target_attention_mask']
    # do not include EOS when generating target
    logits = model(input_ids=input_ids, attention_mask=attention_mask, 
                   decoder_input_ids=target_input_ids[:, :-1], 
                   decoder_attention_mask=target_attention_mask[:, :-1]).logits
    # takes all tensors besides BOS, flattern to one dimension
    target_tokens = target_input_ids[:, 1:].contiguous().view(-1)
    # dimension of logits: (batch_size * sequence_length, vocabulary_size)
    logits = logits.view(-1, logits.size(2))
    non_pad_mask = target_tokens.ne(model.config.pad_token_id)
    loss = F.cross_entropy(logits[non_pad_mask], target_tokens[non_pad_mask], reduction='mean')

    return loss


def rouge(hypothesis, reference, ngram):
    """
    hypothesis: str,
    reference: str,
    ngram: int
    """
    # STUDENT TODO 2B
    if isinstance(hypothesis, str):
        hyp_tokens = hypothesis.split()
    else:
        hyp_tokens = hypothesis

    if isinstance(reference, str):
        ref_tokens = reference.split()
    else:
        ref_tokens = reference

    # lists of ngrams 
    hyp_ngrams = [tuple(hyp_tokens[i:i+ngram]) for i in range(len(hyp_tokens)-ngram+1)]
    ref_ngrams = [tuple(ref_tokens[i:i+ngram]) for i in range(len(ref_tokens)-ngram+1)]

    # count of ngram 
    hyp_count = {ngram: hyp_ngrams.count(ngram) for ngram in set(hyp_ngrams)}
    ref_count = {ngram: ref_ngrams.count(ngram) for ngram in set(ref_ngrams)}

    # count of matching ngram
    match_count = sum([min(hyp_count.get(ngram, 0), ref_count.get(ngram, 0)) for ngram in set(hyp_ngrams)])

    recall = match_count / max(sum(ref_count.values()), 1)
    precision = match_count / max(sum(hyp_count.values()), 1)
    f1 = 2 * (precision * recall) / max((precision + recall), 1e-9)

    return {'recall': recall, 'precision': precision, 'f1': f1}



def greedy_decode(model, input_ids, attention_mask, tokenizer, max_length=62):
    """Greedy decoding
    Args:
        model: the model to use
        input_ids: the input ids, shape [batch_size, seq_len]
        attention_mask: the attention mask, shape [batch_size, seq_len]
        max_length: the maximum length of the generated summary, including the <bos> and <eos> tokens
    Returns:
        the generated summary
    """
    # STUDENT TODO 2C
    model.eval()
    batch_size = input_ids.size(0)
    device = input_ids.device
    generated_summaries = []
    
    for i in range(batch_size):
        input = input_ids[i].unsqueeze(0) # shape [1, seq_len]
        attention = attention_mask[i].unsqueeze(0) # shape [1, seq_len]
        summary_ids = [tokenizer.bos_token_id] # initial summary id
        
        for j in range(max_length - 1):
            current_tokens = torch.tensor(summary_ids, dtype=torch.long, device=device).unsqueeze(0) # shape [1, # of tokens]
            outputs = model(input, attention_mask=attention, decoder_input_ids=current_tokens)
            next_token_id = torch.argmax(outputs.logits[:, -1, :], dim=-1).item() # convert to scalar value
            
            if next_token_id == tokenizer.eos_token_id:
                break
            
            summary_ids.append(next_token_id)

        summary = tokenizer.decode(summary_ids, skip_special_tokens=True)
        generated_summaries.append(summary)

    return generated_summaries

def sampling(model, input_ids, attention_mask, tokenizer, max_length=62):
    """Sample decoding
    Args:
        model: the model to use
        input_ids: the input ids, shape [batch_size, seq_len]
        attention_mask: the attention mask, shape [batch_size, seq_len]
        max_length: the maximum length of the generated summary, including the <bos> and <eos> tokens
    Returns:
        the generated summary
    """
    # STUDENT TODO 2D
    model.eval()
    batch_size = input_ids.size(0)
    device = input_ids.device
    generated_summaries = []
    for i in range(batch_size):
        input = input_ids[i].unsqueeze(0)
        attention = attention_mask[i].unsqueeze(0)
        summary_ids = [tokenizer.bos_token_id]

        for j in range(max_length - 1):
            current_tokens = torch.tensor(summary_ids, dtype=torch.long, device=device).unsqueeze(0)
            outputs = model(input, attention_mask=attention, decoder_input_ids=current_tokens)
            probablities = torch.softmax(outputs.logits[:, -1, :], dim=-1)
            next_token_id = torch.multinomial(probablities, 1).item() # convert to scalar value

            if next_token_id == tokenizer.eos_token_id:
                break

            summary_ids.append(next_token_id)

        summary = tokenizer.decode(summary_ids, skip_special_tokens=True)
        generated_summaries.append(summary)

    return generated_summaries



def beam_search(model, input_ids, attention_mask, tokenizer, max_length=62, beam_size=4, length_penalty=1.0):
    """Beam search decoding
    Args:
        model: the model to use
        input_ids: the input ids, shape [batch_size, seq_len]
        attention_mask: the attention mask, shape [batch_size, seq_len]
        max_length: the maximum length of the generated summary, including the <bos> and <eos> tokens
        beam_size: the beam size
        length_penalty: the length penalty
    Returns:
        the generated summary
    """
    # STUDENT TODO 2E
    model.eval()
    batch_size = input_ids.size(0)
    device = input_ids.device
    generated_summaries = []
    # set a timestamp to make the algorithm faster
    time_stamp = (beam_size-1)*beam_size+1
    
    for i in range(batch_size):
        input = input_ids[i].unsqueeze(0)
        attention = attention_mask[i].unsqueeze(0)
        candidates = [([tokenizer.bos_token_id], 0)]

        end_candidates = []

        while len(end_candidates) < beam_size and len(candidates) > 0:
            new_candidates = []
            current_tokens = [candidate[0] for candidate in candidates]
            current_lengths = [len(tokens) for tokens in current_tokens]
            max_length_batch = max(current_lengths)
            # pad into same length
            decoder_input_ids = torch.zeros(len(current_tokens), max_length_batch, dtype=torch.long, device=device) #[#currenttoken, max_length_batch]
            for id, tokens in enumerate(current_tokens):
                decoder_input_ids[id, :len(tokens)] = torch.tensor(tokens, dtype=torch.long)
            # generate multiple summaries in parallel 
            # generate a tensor using repeat to create copies for each candidate summary. Do not need repeat for decoder_input_ids since it's padded into same length
            outputs = model(input.repeat(len(candidates), 1), attention_mask=attention.repeat(len(candidates), 1), decoder_input_ids=decoder_input_ids)
            probabilities = torch.softmax(outputs.logits[:, -1, :], dim=-1).log()

            explored_candidates = 0
            for id, candidate in enumerate(candidates):
                x, best_candidates = torch.topk(probabilities[id], beam_size)

                for token_id in best_candidates:
                    new_candidate = (candidate[0] + [token_id.item()], candidate[1] + probabilities[id, token_id].item())
                    if token_id.item() == tokenizer.eos_token_id:
                        end_candidates.append(new_candidate)
                    else:
                        new_candidates.append(new_candidate)

                    explored_candidates += 1

                    if explored_candidates >= time_stamp:
                        break

                if explored_candidates >= time_stamp:
                    break
            # find best candidates in this iteration
            candidates = heapq.nlargest(beam_size, new_candidates, key=lambda candidate: candidate[1] / (len(candidate[0]) ** length_penalty))
        # find best candidates from either reach the EOS or still being explored
        end_candidates = heapq.nlargest(beam_size, end_candidates + candidates, key=lambda candidate: candidate[1] / (len(candidate[0]) ** length_penalty))
        select_candidate = end_candidates[0][0] #(id,score)

        summary = tokenizer.decode(select_candidate, skip_special_tokens=True)
        generated_summaries.append(summary)

    return generated_summaries


def beam_search_hyper_parameters():
    return {
        "beam_size": 9,
        "length_penalty": 1.0,
    }   # STUDENT TODO 2F



    