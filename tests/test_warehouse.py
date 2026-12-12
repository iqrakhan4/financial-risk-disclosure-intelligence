from conftest import requires_db


@requires_db
def test_statement_keys_unique():
    from src.db import query
    assert query("""SELECT ticker, metric, fiscal_year, fiscal_quarter FROM core.fact_financial_statements
                    GROUP BY 1,2,3,4 HAVING COUNT(*) > 1""").empty


@requires_db
def test_every_value_traces_to_a_filing():
    from src.db import query
    n = query("SELECT COUNT(*) n FROM core.fact_financial_statements WHERE accession_number IS NULL AND NOT derived").n[0]
    assert n == 0


@requires_db
def test_no_esg_value_without_evidence():
    from src.db import query
    n = query("""SELECT COUNT(*) n FROM esg.fact_esg_disclosures d LEFT JOIN esg.fact_disclosure_evidence e USING (disclosure_id)
                 WHERE e.disclosure_id IS NULL OR e.quote IS NULL""").n[0]
    assert n == 0
