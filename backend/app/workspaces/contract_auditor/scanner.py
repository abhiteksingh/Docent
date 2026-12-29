import re
from typing import Callable, List, Optional

from backend.app.services.numbered_lines import LEFT_OUT

REVIEW_TOKENS = 4_000
_TOKEN = re.compile(r"[A-Za-z]{1,6}|\d{1,3}|[^\sA-Za-z\d]")
PIECE_TOKENS = 60

REVIEW_QUESTIONS = [
    "Who has to pay for losses, damage or claims, and how much?",
    "What must be paid, when, and can the price go up?",
    "How can each side end this, and with how much notice?",
    "Does it continue automatically, and for how long?",
    "Who owns the work, ideas and data?",
    "What is promised or not promised about quality?",
    "How is private information used, shared and protected?",
    "Where and how are disagreements settled?",
    "What is someone not allowed to do, now or afterwards?",
    "Can one side change the terms, hand over the contract, or enter and inspect?",
]

def _tokens(text: str) -> int:
    return len(_TOKEN.findall(text))

def pick_lines(lines: List[dict], embed: Optional[Callable[[List[str]], List[List[float]]]] = None) -> List[int]:
    sizes = [_tokens(f"{index}: {line['text']}") for index, line in enumerate(lines, 1)]
    if sum(sizes) <= REVIEW_TOKENS:
        return list(range(len(lines)))
    groups = [[]]
    for index, size in enumerate(sizes):
        if groups[-1] and sum(sizes[i] for i in groups[-1]) + size > PIECE_TOKENS:
            groups.append([])
        groups[-1].append(index)
    vectors = embed([" ".join(lines[i]["text"] for i in group) for group in groups])
    rankings = [
        sorted(range(len(groups)), key=lambda index: -sum(a * b for a, b in zip(question, vectors[index])))
        for question in embed(REVIEW_QUESTIONS)
    ]
    picked = set()
    room = REVIEW_TOKENS
    for index in [0, *(index for rank in zip(*rankings) for index in rank)]:
        size = sum(sizes[i] for i in groups[index]) + _tokens(LEFT_OUT)
        if index not in picked and size <= room:
            picked.add(index)
            room -= size
    return [i for index in sorted(picked) for i in groups[index]]
