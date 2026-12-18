-- MilkMate database schema (MySQL). Safe to run more than once.
-- The app runs this automatically on start, so you normally do not need to.

CREATE TABLE IF NOT EXISTS vendors (
    id            INT AUTO_INCREMENT PRIMARY KEY,
    owner_name    VARCHAR(100) NOT NULL,
    shop_name     VARCHAR(120) NOT NULL,
    phone         VARCHAR(20)  NOT NULL,
    email         VARCHAR(120) NOT NULL UNIQUE,
    password_hash VARCHAR(255) NOT NULL,
    created_at    TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS customers (
    id              INT AUTO_INCREMENT PRIMARY KEY,
    vendor_id       INT NOT NULL,
    name            VARCHAR(100) NOT NULL,
    phone           VARCHAR(20)  NULL,
    address         VARCHAR(255) NULL,
    milk_type       ENUM('cow','buffalo') NOT NULL DEFAULT 'cow',
    morning_qty     DECIMAL(6,2)  NOT NULL DEFAULT 0,
    evening_qty     DECIMAL(6,2)  NOT NULL DEFAULT 0,
    rate_per_litre  DECIMAL(8,2)  NOT NULL,
    opening_balance DECIMAL(10,2) NOT NULL DEFAULT 0,
    status          ENUM('active','inactive') NOT NULL DEFAULT 'active',
    created_at      TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_customers_vendor FOREIGN KEY (vendor_id)
        REFERENCES vendors(id) ON DELETE CASCADE,
    INDEX idx_customers_vendor (vendor_id, status)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS deliveries (
    id            INT AUTO_INCREMENT PRIMARY KEY,
    vendor_id     INT NOT NULL,
    customer_id   INT NOT NULL,
    delivery_date DATE NOT NULL,
    shift         ENUM('morning','evening') NOT NULL,
    milk_type     ENUM('cow','buffalo') NOT NULL,
    quantity      DECIMAL(6,2) NOT NULL DEFAULT 0,
    rate          DECIMAL(8,2) NOT NULL,
    status        ENUM('delivered','missed') NOT NULL DEFAULT 'delivered',
    CONSTRAINT fk_deliveries_vendor FOREIGN KEY (vendor_id)
        REFERENCES vendors(id) ON DELETE CASCADE,
    CONSTRAINT fk_deliveries_customer FOREIGN KEY (customer_id)
        REFERENCES customers(id) ON DELETE RESTRICT,
    UNIQUE KEY uq_delivery (customer_id, delivery_date, shift),
    INDEX idx_deliveries_vendor_date (vendor_id, delivery_date)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS payments (
    id          INT AUTO_INCREMENT PRIMARY KEY,
    vendor_id   INT NOT NULL,
    customer_id INT NOT NULL,
    amount      DECIMAL(10,2) NOT NULL,
    method      ENUM('cash','upi','online') NOT NULL,
    paid_on     DATE NOT NULL,
    note        VARCHAR(255) NULL,
    created_at  TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_payments_vendor FOREIGN KEY (vendor_id)
        REFERENCES vendors(id) ON DELETE CASCADE,
    CONSTRAINT fk_payments_customer FOREIGN KEY (customer_id)
        REFERENCES customers(id) ON DELETE RESTRICT,
    INDEX idx_payments_vendor_date (vendor_id, paid_on)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- Stock = sum of stock_entries (purchases are +, spoilage/adjustments are -)
--         minus litres delivered. The app calculates it, so it never drifts.
CREATE TABLE IF NOT EXISTS stock_entries (
    id         INT AUTO_INCREMENT PRIMARY KEY,
    vendor_id  INT NOT NULL,
    milk_type  ENUM('cow','buffalo') NOT NULL,
    entry_date DATE NOT NULL,
    litres     DECIMAL(10,2) NOT NULL,
    note       VARCHAR(255) NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_stock_entries_vendor FOREIGN KEY (vendor_id)
        REFERENCES vendors(id) ON DELETE CASCADE,
    INDEX idx_stock_entries_vendor (vendor_id, milk_type)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS stock_settings (
    vendor_id  INT NOT NULL,
    milk_type  ENUM('cow','buffalo') NOT NULL,
    low_limit  DECIMAL(10,2) NOT NULL DEFAULT 20,
    PRIMARY KEY (vendor_id, milk_type),
    CONSTRAINT fk_stock_settings_vendor FOREIGN KEY (vendor_id)
        REFERENCES vendors(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
