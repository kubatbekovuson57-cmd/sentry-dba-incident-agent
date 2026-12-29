-- Pre-deployment migration audit sample
-- Contains two critical production hazards:
-- 1. Unfiltered DELETE without a WHERE clause (full table wipe risk)
-- 2. Blocking CREATE INDEX without CONCURRENTLY on a high-traffic table

DELETE FROM user_sessions;

CREATE INDEX idx_orders_customer_status ON orders (customer_id, status);
