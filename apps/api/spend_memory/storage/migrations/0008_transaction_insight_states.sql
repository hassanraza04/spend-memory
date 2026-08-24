CREATE TABLE transaction_insight_states (
    raw_transaction_id UUID PRIMARY KEY REFERENCES raw_transactions(raw_transaction_id),
    state VARCHAR NOT NULL,
    reason VARCHAR,
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT current_timestamp,
    CHECK (state IN ('included', 'excluded')),
    CHECK (reason IS NULL OR length(reason) <= 300)
);
