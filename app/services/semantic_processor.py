import hashlib
import threading
from urllib.parse import quote_plus

import tree_sitter_java as tsjava
from tree_sitter import Language, Parser

from app.core.config import settings

# -----------------------------------------
# 1. TREE-SITTER INITIALIZATION
# -----------------------------------------

JAVA_LANGUAGE = Language(tsjava.language())


def create_parser():
    return Parser(JAVA_LANGUAGE)


# -----------------------------------------
# 2. AST CHUNK EXTRACTION
# -----------------------------------------


def extract_java_chunks(source_code: str):

    source = source_code.encode("utf-8")

    parser = create_parser()

    tree = parser.parse(source)

    chunks = []

    target_nodes = {
        "class_declaration",
        "interface_declaration",
        "enum_declaration",
        "record_declaration",
        "method_declaration",
        "constructor_declaration",
    }

    def traverse(node):

        if node.type in target_nodes:
            chunks.append(
                {
                    "type": node.type,
                    "content": source[node.start_byte : node.end_byte].decode("utf-8"),
                    "start_line": node.start_point.row + 1,
                    "end_line": node.end_point.row + 1,
                }
            )

        for child in node.children:
            traverse(child)

    traverse(tree.root_node)

    # Fallback for files without recognized declarations
    if not chunks and source_code.strip():
        chunks.append(
            {
                "type": "source_file",
                "content": source_code,
                "start_line": 1,
                "end_line": len(source_code.splitlines()),
            }
        )

    return chunks


# -----------------------------------------
# 3. HUGGINGFACE EMBEDDING MODEL
# -----------------------------------------

_embedding_model = None
_embedding_model_lock = threading.Lock()
_retrieval_lock = threading.Lock()


def get_embedding_model():

    global _embedding_model

    if _embedding_model is None:
        with _embedding_model_lock:
            # Multiple first requests can arrive together. Only one should
            # construct the ONNX model; the rest reuse the initialized instance.
            if _embedding_model is None:
                from llama_index.embeddings.fastembed import FastEmbedEmbedding

                _embedding_model = FastEmbedEmbedding(model_name=settings.EMBEDDING_MODEL)

    return _embedding_model


# -----------------------------------------
# 4. PGVECTOR CONNECTION
# -----------------------------------------


def create_vector_store():
    # The vector store uses SQLAlchemy's synchronous PostgreSQL driver. Build
    # its URL from the same Neon setting while preserving URL-escaped secrets.
    from urllib.parse import urlparse

    from llama_index.vector_stores.postgres import PGVectorStore

    parsed = urlparse(settings.DATABASE_URL)
    connection_string = (
        f"postgresql+psycopg2://{quote_plus(parsed.username or '')}:"
        f"{quote_plus(parsed.password or '')}@{parsed.hostname}:{parsed.port or 5432}"
        f"{parsed.path}?sslmode=require"
    )
    async_connection_string = (
        f"postgresql+asyncpg://{quote_plus(parsed.username or '')}:"
        f"{quote_plus(parsed.password or '')}@{parsed.hostname}:{parsed.port or 5432}"
        f"{parsed.path}?ssl=require"
    )

    return PGVectorStore.from_params(
        connection_string=connection_string,
        async_connection_string=async_connection_string,
        table_name="code_chunks",
        embed_dim=384,
        perform_setup=True,
    )


def clear_repository_vectors(repo_id):
    """Remove prior vectors for a repo before a full snapshot reindex."""
    from urllib.parse import urlparse

    from sqlalchemy import create_engine, text

    parsed = urlparse(settings.DATABASE_URL)
    url = (
        f"postgresql+psycopg2://{quote_plus(parsed.username or '')}:"
        f"{quote_plus(parsed.password or '')}@{parsed.hostname}:{parsed.port or 5432}"
        f"{parsed.path}?sslmode=require"
    )
    engine = create_engine(url)
    try:
        with engine.begin() as connection:
            connection.execute(
                text("DELETE FROM public.data_code_chunks WHERE metadata_->>'repo_id' = :repo_id"),
                {"repo_id": str(repo_id)},
            )
    finally:
        engine.dispose()


def clear_file_vectors(repo_id, file_path):
    """Delete only one file's vectors, scoped to its repository."""
    from urllib.parse import urlparse

    from sqlalchemy import create_engine, text

    parsed = urlparse(settings.DATABASE_URL)
    url = (
        f"postgresql+psycopg2://{quote_plus(parsed.username or '')}:"
        f"{quote_plus(parsed.password or '')}@{parsed.hostname}:{parsed.port or 5432}"
        f"{parsed.path}?sslmode=require"
    )
    engine = create_engine(url)
    try:
        with engine.begin() as connection:
            connection.execute(
                text(
                    "DELETE FROM public.data_code_chunks WHERE metadata_->>'repo_id' = :repo_id AND metadata_->>'file_path' = :file_path"
                ),
                {"repo_id": str(repo_id), "file_path": file_path},
            )
    finally:
        engine.dispose()


# -----------------------------------------
# 5. LLAMAINDEX DOCUMENT CREATION
# -----------------------------------------


def create_documents(chunks, repo_id, file_path):
    from llama_index.core import Document

    documents = []

    for chunk in chunks:
        documents.append(
            Document(
                id_=hashlib.sha256(
                    f"{repo_id}:{file_path}:{chunk['type']}:{chunk['start_line']}:{chunk['end_line']}:{chunk['content']}".encode(
                        "utf-8"
                    )
                ).hexdigest(),
                text=chunk["content"],
                metadata={
                    "repo_id": str(repo_id),
                    "file_path": file_path,
                    "chunk_type": chunk["type"],
                    "start_line": chunk["start_line"],
                    "end_line": chunk["end_line"],
                },
            )
        )

    return documents


# -----------------------------------------
# 6. STORE EMBEDDINGS IN PGVECTOR
# -----------------------------------------


def index_chunks(chunks, repo_id, file_path):
    from llama_index.core import StorageContext, VectorStoreIndex

    documents = create_documents(chunks, repo_id, file_path)

    if not documents:
        return 0

    embed_model = get_embedding_model()

    vector_store = create_vector_store()

    storage_context = StorageContext.from_defaults(vector_store=vector_store)

    VectorStoreIndex.from_documents(
        documents, storage_context=storage_context, embed_model=embed_model, show_progress=False
    )

    return len(documents)


def retrieve_code(query: str, repo_id: int, top_k: int = 5):
    """Retrieve relevant stored Java chunks scoped to a GitHub repository."""
    # FastEmbed/ONNX inference can briefly exceed the small API memory limit
    # when separate requests embed queries at the same time. Keep retrieval
    # (including model access) single-file across both /search and /ask.
    with _retrieval_lock:
        from llama_index.core import VectorStoreIndex
        from llama_index.core.vector_stores import FilterOperator, MetadataFilter, MetadataFilters

        vector_store = create_vector_store()
        index = VectorStoreIndex.from_vector_store(
            vector_store=vector_store,
            embed_model=get_embedding_model(),
        )
        retriever = index.as_retriever(
            similarity_top_k=top_k,
            filters=MetadataFilters(
                filters=[
                    MetadataFilter(key="repo_id", value=str(repo_id), operator=FilterOperator.EQ)
                ]
            ),
        )
        results = retriever.retrieve(query)
        return [
            {
                "text": result.node.get_content(),
                "file_path": result.node.metadata.get("file_path"),
                "chunk_type": result.node.metadata.get("chunk_type"),
                "start_line": result.node.metadata.get("start_line"),
                "end_line": result.node.metadata.get("end_line"),
                "score": result.score,
            }
            for result in results
        ]
