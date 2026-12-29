"""Try a search without the LLM.  Run: python -m search "What is our refund policy?" """
import sys

from embedding.embedder import embed_query
from search import index

query = " ".join(sys.argv[1:]) or "What is our refund policy?"
for hit in index.search(query, embed_query(query)):
    print(f"{hit['score']:.3f}  {hit['file_name']} > {hit['section'] or '-'}\n       {hit['chunk_text'][:110]!r}")
