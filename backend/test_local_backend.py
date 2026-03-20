"""
Test end-to-end del backend locale (Neo4j + Ollama)
Verifica che il flusso completo funzioni senza API cloud.
"""
import os
import sys
import json

# Assicurati che il path sia corretto
sys.path.insert(0, os.path.dirname(__file__))

# Carica .env
from dotenv import load_dotenv
project_root = os.path.join(os.path.dirname(__file__), '..')
load_dotenv(os.path.join(project_root, '.env'), override=True)


def test_1_neo4j_connection():
    """Test 1: Connessione Neo4j"""
    print("\n=== Test 1: Connessione Neo4j ===")
    from app.services.neo4j_backend import Neo4jBackend

    backend = Neo4jBackend()
    print(f"  URI: {backend.uri}")
    print(f"  Driver OK: {backend._driver is not None}")

    # Test query
    with backend._driver.session() as session:
        result = session.run("RETURN 1 AS n")
        record = result.single()
        assert record["n"] == 1, "Query di test fallita"
    print("  Query test: OK")
    backend.close()
    print("  PASS")


def test_2_ollama_llm():
    """Test 2: LLM via Ollama"""
    print("\n=== Test 2: LLM via Ollama ===")
    from app.utils.llm_client import LLMClient

    client = LLMClient()
    print(f"  Model: {client.model}")
    print(f"  Base URL: {client.base_url}")

    response = client.chat(
        messages=[{"role": "user", "content": "What is 2+2? Answer with just the number."}],
        temperature=0.0,
        max_tokens=50
    )
    print(f"  Risposta LLM: {repr(response.strip()[:100])}")
    assert len(response.strip()) > 0, "Risposta vuota dal LLM"
    print("  PASS")


def test_3_embedding_service():
    """Test 3: Servizio embedding locale"""
    print("\n=== Test 3: Embedding Service ===")
    from app.services.embedding_service import EmbeddingService

    service = EmbeddingService()
    embeddings = service.embed(["ciao mondo", "hello world"])
    print(f"  Modello: {service.model_name}")
    print(f"  Dimensioni: {service.dimensions}")
    print(f"  2 testi -> {len(embeddings)} vettori, dim={len(embeddings[0])}")
    assert len(embeddings) == 2
    assert len(embeddings[0]) > 0
    print("  PASS")


def test_4_graph_lifecycle():
    """Test 4: Ciclo di vita del grafo (create -> ontology -> ingest -> query -> delete)"""
    print("\n=== Test 4: Ciclo di vita del grafo ===")
    from app.services.neo4j_backend import Neo4jBackend

    backend = Neo4jBackend()
    graph_id = "test_mirofish_001"

    # Cleanup precedente
    try:
        backend.delete_graph(graph_id)
    except Exception:
        pass

    # 1. Crea grafo
    result_id = backend.create_graph(graph_id, "Test Graph", "Test description")
    print(f"  Grafo creato: {result_id}")
    assert result_id == graph_id

    # 2. Imposta ontologia
    ontology = {
        "entity_types": [
            {"name": "Person", "description": "Una persona", "attributes": []},
            {"name": "Organization", "description": "Un'organizzazione", "attributes": []},
        ],
        "edge_types": [
            {
                "name": "WORKS_AT",
                "description": "Lavora presso",
                "source_targets": [{"source": "Person", "target": "Organization"}],
                "attributes": []
            }
        ]
    }
    backend.set_ontology(graph_id, ontology)
    print("  Ontologia impostata")

    # 3. Ingerisci testo
    test_text = (
        "Marco Rossi è un ingegnere software che lavora presso Google Italia. "
        "Maria Bianchi è la CEO di OpenAI Italia. "
        "Marco e Maria collaborano su un progetto di intelligenza artificiale."
    )
    episode_id = backend.ingest_text(graph_id, test_text)
    print(f"  Testo ingerito, episode_id: {episode_id[:8]}...")

    # 4. Verifica episode status
    status = backend.get_episode_status(episode_id)
    print(f"  Episode status: {status}")
    assert status is True

    # 5. Ottieni nodi
    nodes = backend.get_all_nodes(graph_id)
    print(f"  Nodi trovati: {len(nodes)}")
    for n in nodes:
        print(f"    - {n.name} ({', '.join(n.labels)}): {n.summary[:60]}...")

    # 6. Ottieni archi
    edges = backend.get_all_edges(graph_id)
    print(f"  Archi trovati: {len(edges)}")
    for e in edges:
        print(f"    - [{e.name}] {e.fact[:60]}...")

    # 7. Cerca
    search_result = backend.search(graph_id, "Marco Rossi", limit=5, scope="both")
    print(f"  Ricerca 'Marco Rossi': {len(search_result.facts)} fatti trovati")
    for f in search_result.facts[:3]:
        print(f"    - {f[:80]}...")

    # 8. Elimina
    backend.delete_graph(graph_id)
    nodes_after = backend.get_all_nodes(graph_id)
    print(f"  Dopo eliminazione: {len(nodes_after)} nodi")
    assert len(nodes_after) == 0

    backend.close()
    print("  PASS")


def test_5_entity_extractor():
    """Test 5: Estrazione entità via LLM"""
    print("\n=== Test 5: Entity Extractor ===")
    from app.services.entity_extractor import EntityExtractor

    extractor = EntityExtractor()
    ontology = {
        "entity_types": [
            {"name": "Person", "description": "Una persona", "attributes": []},
            {"name": "Company", "description": "Un'azienda", "attributes": []},
        ],
        "edge_types": [
            {"name": "WORKS_AT", "description": "Lavora presso", "source_targets": [], "attributes": []}
        ]
    }

    result = extractor.extract_from_text(
        "Luca Verdi lavora come data scientist presso Amazon. "
        "Sara Neri è la fondatrice di TechStartup Milano.",
        ontology
    )

    print(f"  Entità estratte: {len(result.entities)}")
    for e in result.entities:
        print(f"    - {e.name} ({e.entity_type}): {e.summary}")
    print(f"  Relazioni estratte: {len(result.relations)}")
    for r in result.relations:
        print(f"    - {r.source} --[{r.relation_type}]--> {r.target}: {r.fact}")

    assert len(result.entities) > 0, "Nessuna entità estratta"
    print("  PASS")


if __name__ == "__main__":
    print("=" * 60)
    print("TEST END-TO-END: Backend Locale (Neo4j + Ollama)")
    print("=" * 60)

    tests = [
        test_1_neo4j_connection,
        test_2_ollama_llm,
        test_3_embedding_service,
        test_4_graph_lifecycle,
        test_5_entity_extractor,
    ]

    passed = 0
    failed = 0

    for test in tests:
        try:
            test()
            passed += 1
        except Exception as e:
            print(f"  FAIL: {e}")
            import traceback
            traceback.print_exc()
            failed += 1

    print("\n" + "=" * 60)
    print(f"RISULTATI: {passed} passati, {failed} falliti su {len(tests)} test")
    print("=" * 60)
