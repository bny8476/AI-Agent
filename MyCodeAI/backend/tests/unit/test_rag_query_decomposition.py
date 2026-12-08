from backend.app.rag.query_decomposition import decompose_query, detect_topics


def test_single_topic_and_unknown_queries_stay_single():
    q1 = "How does ChromaVectorStore perform similarity search?"
    assert detect_topics(q1) == ["vector_store"]
    assert decompose_query(q1) == [q1]

    q_unknown = "What is the meaning of life, universe, and everything?"
    assert detect_topics(q_unknown) == []
    assert decompose_query(q_unknown) == [q_unknown]

    # Conjunctions alone do not trigger multi-topic
    q_conj = "How does ChromaDB store, persist, and query vectors with cosine distance?"
    assert len(detect_topics(q_conj)) == 1
    assert decompose_query(q_conj) == [q_conj]


def test_two_topic_and_broad_architecture_decomposition():
    q_two = "How are embeddings generated and stored in ChromaDB?"
    assert set(detect_topics(q_two)) == {"embeddings", "vector_store"}
    # Both belong to the embeddings+vector_store group, or if grouped, <= 3 subqueries
    subs_two = decompose_query(q_two)
    assert len(subs_two) <= 3

    q_broad = (
        "Explain the RAG architecture, including ingestion, embeddings, "
        "vector storage, retrieval, and ChatGPT integration."
    )
    topics = detect_topics(q_broad)
    assert len(topics) >= 4
    subs = decompose_query(q_broad)
    assert 2 <= len(subs) <= 3


def test_auth_and_project_ownership_decomposition():
    q_auth = "How does authentication work, and how are project ownership and API permissions enforced?"
    topics = detect_topics(q_auth)
    assert "auth_security" in topics
    assert len(decompose_query(q_auth)) <= 3


def test_targeted_six_component_ingestion_decomposition():
    q_full = (
        "Explain the complete Code RAG ingestion lifecycle: how CodeLoader loads project files, "
        "TextChunker splits source code, OllamaEmbeddingClient generates embeddings, "
        "ChromaVectorStore stores vectors, RAGIngestionService coordinates ingestion, "
        "and RAGVersionRegistry manages active index versions."
    )
    subs = decompose_query(q_full)
    assert subs == [
        "CodeLoader project file loading and TextChunker source code splitting.",
        "OllamaEmbeddingClient embedding generation and ChromaVectorStore vector storage.",
        "RAGIngestionService ingestion orchestration and RAGVersionRegistry get_active_version set_active_version active version management.",
    ]

    # Loading-only or ingestion-only queries must NOT trigger 3-subquery split
    q_load = "How does CodeLoader load project files?"
    assert decompose_query(q_load) == [q_load]

    q_ingest = "How does ingestion work?"
    assert decompose_query(q_ingest) == [q_ingest]
