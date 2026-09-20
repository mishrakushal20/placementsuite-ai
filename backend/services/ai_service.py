from sentence_transformers import SentenceTransformer
from sklearn.metrics.pairwise import cosine_similarity

# 🔥 Load model
model = SentenceTransformer('all-MiniLM-L6-v2')


def get_similarity_score(answer: str, expected: str):
    embeddings = model.encode([answer, expected])

    score = cosine_similarity(
        [embeddings[0]],
        [embeddings[1]]
    )[0][0]

    return score