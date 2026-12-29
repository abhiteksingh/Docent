import math
import re
import unicodedata
from collections import Counter
from typing import List, Tuple

_PLAIN_MARKS = str.maketrans({**dict.fromkeys("\u2010\u2011\u2012\u2013\u2212", "-"), "\u2014": " - ", "\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"'})

def plain_text(text: str) -> str:
    text = re.sub(r"(?<=\d)\u2014(?=\d)", "-", re.sub(r"\u00ad\s*", "", text))
    text = unicodedata.normalize("NFKC", text).translate(_PLAIN_MARKS)
    return " ".join("".join(char for char in text if unicodedata.category(char) != "Cf").split())

class SimpleBM25:
    def __init__(self, corpus: List[str], k1: float = 1.5, b: float = 0.75):
        self.k1 = k1
        self.b = b
        self.corpus_size = len(corpus)
        self.avg_doc_len = 0.0
        self.corpus = corpus

        self.doc_tokens = []
        self.doc_lens = []
        for doc in corpus:
            tokens = self._tokenize(doc)
            self.doc_tokens.append(tokens)
            self.doc_lens.append(len(tokens))

        if self.corpus_size > 0:
            self.avg_doc_len = sum(self.doc_lens) / self.corpus_size

        self.df = Counter()
        for tokens in self.doc_tokens:
            unique_tokens = set(tokens)
            for token in unique_tokens:
                self.df[token] += 1

    def _tokenize(self, text: str) -> List[str]:
        return re.findall(r'\b\w+\b', text.lower())

    def search(self, query: str, k: int = 5) -> List[Tuple[str, float]]:
        query_tokens = self._tokenize(query)
        scores = []

        for idx in range(self.corpus_size):
            doc_len = self.doc_lens[idx]
            doc_tf = Counter(self.doc_tokens[idx])
            score = 0.0

            for token in query_tokens:
                if token not in self.df:
                    continue

                df_t = self.df[token]
                idf = math.log((self.corpus_size - df_t + 0.5) / (df_t + 0.5) + 1.0)

                tf = doc_tf[token]
                numerator = tf * (self.k1 + 1.0)
                denominator = tf + self.k1 * (1.0 - self.b + self.b * (doc_len / (self.avg_doc_len or 1.0)))
                score += idf * (numerator / denominator)

            scores.append((self.corpus[idx], score))

        scores.sort(key=lambda x: x[1], reverse=True)
        return scores[:k]


def reciprocal_rank_fusion(
    dense_results: List[Tuple[str, float]],
    sparse_results: List[Tuple[str, float]],
    rrf_k: int = 60,
    top_k: int = 3,
    dense_weight: float = 1.0,
    sparse_weight: float = 1.0
) -> List[str]:
    rrf_scores = {}

    for rank, (text, _) in enumerate(dense_results, start=1):
        rrf_scores[text] = rrf_scores.get(text, 0.0) + dense_weight * (1.0 / (rrf_k + rank))

    for rank, (text, _) in enumerate(sparse_results, start=1):
        rrf_scores[text] = rrf_scores.get(text, 0.0) + sparse_weight * (1.0 / (rrf_k + rank))

    sorted_texts = sorted(rrf_scores.keys(), key=lambda x: rrf_scores[x], reverse=True)
    return sorted_texts[:top_k]
