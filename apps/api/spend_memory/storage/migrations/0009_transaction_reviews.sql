CREATE TABLE transaction_reviews (
    raw_transaction_id UUID PRIMARY KEY REFERENCES raw_transactions(raw_transaction_id),
    decision VARCHAR NOT NULL,
    decided_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT current_timestamp,
    CHECK (decision IN ('accepted', 'dismissed'))
);
