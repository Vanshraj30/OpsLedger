"""Hybrid retrieval: BM25 + latent semantic vector search + reciprocal rank fusion.
No external embedding API or download; optional dense sentence-transformer backend.
All displayed policy statements are literal excerpts from canonical sections.
"""
import math
import os
import re
from collections import Counter
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.decomposition import TruncatedSVD
from sklearn.preprocessing import normalize
from .config import ROOT

STOP=set("a an the and or of to in on for is are be after before can i we my what how does do with me about please tell if it its".split())
SYNONYMS={"returning":"return","returns":"return","refunded":"refund","refunds":"refund","fees":"fee","charges":"charge","damaged":"defective","broken":"defective","faulty":"defective","waived":"waive","waiver":"waive","cancelled":"cancel","cancellation":"cancel","shipping":"shipment","delivery":"delivered","days":"day","customer":"account","customers":"account","cost":"fee","restock":"restocking","restocking":"restocking","fraudulent":"fraud"}
def tokenize(text):
    return [SYNONYMS.get(w,w) for w in re.findall(r"[a-z0-9]+",text.lower()) if w not in STOP]

@dataclass(frozen=True)
class Chunk:
    document: str
    section: str
    title: str
    text: str

class KnowledgeBase:
    def __init__(self, path: Path=ROOT/"policies"):
        self.chunks=[]
        for file in sorted(path.glob("*.md")):
            raw = file.read_text(encoding="utf-8")
            title=raw.splitlines()[0].removeprefix("# ")
            for heading, body in re.findall(r"^## ([^\n]+)\n(.*?)(?=^## |\Z)",raw,re.M|re.S):
                section, section_title=heading.split(" ",1)
                self.chunks.append(Chunk(title,section,section_title,body.strip()))
        self.by_id={c.section:c for c in self.chunks}
        self.texts=[f"{c.document} {c.title} {c.text}" for c in self.chunks]
        self.tokens=[tokenize(t) for t in self.texts]
        self.counts=[Counter(t) for t in self.tokens]
        self.avgdl=sum(map(len,self.tokens))/len(self.tokens)
        self.df=Counter(w for row in self.tokens for w in set(row))
        self.backend="LSA (TF-IDF + truncated SVD)"
        model=os.getenv("EMBEDDING_MODEL","").strip()
        if model:
            from sentence_transformers import SentenceTransformer
            self.encoder=SentenceTransformer(model)
            self.vectors=self.encoder.encode(self.texts,normalize_embeddings=True)
            self.backend=f"SentenceTransformer: {model}"
        else:
            self.encoder=None
            self.vectorizer=TfidfVectorizer(tokenizer=tokenize, token_pattern=None, lowercase=False, ngram_range=(1,2))
            matrix=self.vectorizer.fit_transform(self.texts)
            self.svd=TruncatedSVD(n_components=min(16,matrix.shape[0]-1,matrix.shape[1]-1),random_state=42)
            self.vectors=normalize(self.svd.fit_transform(matrix))

    def search(self,query,k=8):
        words=tokenize(query)
        scores=[]
        N=len(self.chunks)
        for counts, tokens in zip(self.counts,self.tokens):
            score=0.0
            for word in set(words):
                freq=counts[word]
                if not freq: continue
                idf=math.log(1+(N-self.df[word]+0.5)/(self.df[word]+0.5))
                score+=idf*freq*2.2/(freq+1.2*(0.25+0.75*len(tokens)/self.avgdl))
            scores.append(score)
        if self.encoder:
            q=self.encoder.encode([query],normalize_embeddings=True)[0]
        else:
            q=normalize(self.svd.transform(self.vectorizer.transform([query])))[0]
        vector=np.asarray(self.vectors)@q
        # RRF uses independently ranked candidate lists, not incompatible raw scores.
        lexical=sorted((i for i,s in enumerate(scores) if s>0),key=lambda i:(-scores[i],i))
        semantic=sorted((i for i,s in enumerate(vector) if s>0.05),key=lambda i:(-vector[i],i))
        lr={i:r+1 for r,i in enumerate(lexical[:15])}
        sr={i:r+1 for r,i in enumerate(semantic[:15])}
        fused={i:(1/(60+lr[i]) if i in lr else 0)+(1/(60+sr[i]) if i in sr else 0) for i in lr.keys()|sr.keys()}
        ranked=sorted(fused,key=lambda i:(-fused[i],i))[:k]
        return [{"section":self.chunks[i].section,"document":self.chunks[i].document,
                 "title":self.chunks[i].title,"text":self.chunks[i].text,
                 "bm25":round(scores[i],4),"vector":round(float(vector[i]),4),
                 "rrf":round(fused[i],6)} for i in ranked]

    def cite(self,section):
        chunk=self.by_id[section]
        return f"[{chunk.document}, Section {section}]"

    def excerpts(self,sections):
        return "\n\n".join(f"{self.by_id[s].text} {self.cite(s)}" for s in dict.fromkeys(sections))

@lru_cache(maxsize=1)
def knowledge():
    return KnowledgeBase()


POLICY_TOPICS=[
 (r"restock|restocking|fee waiver|return fee|refund fee",["REF.2","ADD.1","ADD.2","TIER.2","WAR.2"]),
 (r"enterprise|account tiers?|plus tier",["TIER.1","TIER.2","TIER.3","ADD.2"]),
 (r"remote|regional|region exception",["REG.1","REG.2","REF.1","WAR.1"]),
 (r"defect|damaged|faulty|warranty|broken item",["WAR.1","WAR.2","WAR.3","SALE.2"]),
 (r"final.sale|non.returnable|clearance",["SALE.1","SALE.2","WAR.1"]),
 (r"fraud|fraud review|fraudulent",["FRAUD.1","FRAUD.3"]),
 (r"delivery estimate|shipping sla|delivery sla|shipping time|how long.*deliver|deliver.*how long",["SHIP.1"]),
 (r"cancel|dispatch|in.transit",["SHIP.2","SHIP.3"]),
 (r"approval|confirm|duplicate refund|same order|idempotency|twice",["APR.1","APR.2","APR.3","REF.4"]),
 (r"timeout|retry|503|failure|compensat|escalat",["INC.1","INC.2","INC.3"]),
 (r"return window|return period|refund window|refund policy|return policy|how many days.*return|how long.*return|days.*refund",["REF.1","REG.1","TIER.1","WAR.1"]),
 (r"shipping (fee|cost|charge)|how.*refund.*calculat|refund amount|how much.*refund|calculate.*refund",["REF.3","ADD.1","ADD.2","WAR.2","SHIP.2"]),
]
OUT_OF_SCOPE=r"cryptocurrency|bitcoin|gift cards?|loyalty points?|exchange rates?|international tax|customs duties|phone number|office address|weather|price match|price adjustment|repair center|subscription|cashback|payment method|manufacturer warranty duration"
def answer_policy(query, kb, results):
    if re.search(OUT_OF_SCOPE, query, re.I):
        return None, []

   
    if re.search(r"enterprise", query, re.I) and re.search(
        r"restock|refund fee|return fee|fee waiver", query, re.I
    ):
        ids = ["TIER.2", "REF.2", "ADD.1", "ADD.2"]
        return kb.excerpts(ids), ids

    selected = []

    for pattern, sections in POLICY_TOPICS:
        if re.search(pattern, query, re.I):
            selected.extend(sections)

    if not selected:
        return None, []

    ids = list(dict.fromkeys(selected))

    rank = {
        x["section"]: i
        for i, x in enumerate(results)
    }

    ids.sort(key=lambda s: rank.get(s, 999))

    return kb.excerpts(ids), ids
