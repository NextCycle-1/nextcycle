PRAGMA foreign_keys = ON;

CREATE TABLE waste_categories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    recyclable INTEGER NOT NULL,
    disposal_method TEXT
);
CREATE TABLE smart_bins (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    location TEXT NOT NULL,
    fill_level REAL DEFAULT 0,
    capacity REAL NOT NULL,
    status TEXT DEFAULT 'normal',
    latitude REAL,
    longitude REAL,
    reading_source TEXT NOT NULL DEFAULT 'simulated',
    reading_at TEXT
);
CREATE TABLE users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    full_name TEXT NOT NULL,
    email TEXT NOT NULL COLLATE NOCASE UNIQUE,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'citizen' CHECK (role IN ('citizen','admin','worker')),
    active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0,1)),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE waste_records (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    category_id INTEGER REFERENCES waste_categories(id),
    bin_id INTEGER REFERENCES smart_bins(id),
    location TEXT NOT NULL,
    description TEXT,
    status TEXT DEFAULT 'pending',
    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
    reporter_id INTEGER REFERENCES users(id),
    latitude REAL,
    longitude REAL,
    image_path TEXT
);
CREATE TABLE ai_classification_records (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    waste_record_id INTEGER NOT NULL REFERENCES waste_records(id),
    predicted_category_id INTEGER REFERENCES waste_categories(id),
    confidence REAL,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
    method TEXT NOT NULL DEFAULT 'rules',
    model_version TEXT
);
CREATE TABLE collection_assignments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    bin_id INTEGER NOT NULL REFERENCES smart_bins(id),
    worker_id INTEGER NOT NULL REFERENCES users(id),
    assigned_by INTEGER REFERENCES users(id),
    scheduled_for TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'assigned'
        CHECK (status IN ('assigned','in_progress','completed','cancelled')),
    route_order INTEGER,
    notes TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE collection_records (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    bin_id INTEGER REFERENCES smart_bins(id),
    collected_weight REAL,
    worker_id INTEGER,
    collection_time TEXT DEFAULT CURRENT_TIMESTAMP,
    assignment_id INTEGER REFERENCES collection_assignments(id),
    status TEXT NOT NULL DEFAULT 'completed',
    collected_weight_unit TEXT
);
CREATE TABLE recycling_records (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    collection_id INTEGER NOT NULL REFERENCES collection_records(id),
    category_id INTEGER NOT NULL REFERENCES waste_categories(id),
    quantity REAL NOT NULL,
    recycling_status TEXT DEFAULT 'pending',
    quantity_unit TEXT
);
CREATE TABLE report_status_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    waste_record_id INTEGER NOT NULL REFERENCES waste_records(id),
    changed_by INTEGER REFERENCES users(id),
    old_status TEXT,
    new_status TEXT NOT NULL,
    note TEXT,
    changed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE bin_readings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    bin_id INTEGER NOT NULL REFERENCES smart_bins(id),
    fill_level REAL NOT NULL CHECK (fill_level >= 0 AND fill_level <= 100),
    source TEXT NOT NULL DEFAULT 'simulated'
        CHECK (source IN ('simulated','device','manual')),
    recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE schema_migrations (
    version INTEGER PRIMARY KEY,
    applied_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
INSERT INTO schema_migrations(version) VALUES (1);

INSERT INTO waste_categories(name,recyclable,disposal_method) VALUES
    ('Plastic',1,'Plastic recycling'),
    ('Paper',1,'Paper recycling'),
    ('Metal',1,'Metal recycling'),
    ('Glass',1,'Glass recycling'),
    ('Organic',0,'Composting'),
    ('E-waste',1,'Authorised e-waste recycling'),
    ('Hazardous',0,'Specialised disposal'),
    ('Cardboard',1,'Cardboard recycling');

INSERT INTO smart_bins(location,fill_level,capacity,status,reading_source) VALUES
    ('Kalyan Station',92,100,'critical','simulated'),
    ('Birla College',45,100,'normal','simulated'),
    ('Khadakpada',78,150,'high','simulated'),
    ('Shahad',25,100,'normal','simulated'),
    ('Durgadi Fort',97,150,'critical','simulated'),
    ('Kalyan Station',92,100,'critical','simulated'),
    ('Birla College',45,100,'normal','simulated'),
    ('Khadakpada',78,150,'high','simulated'),
    ('Shahad',25,100,'normal','simulated'),
    ('Durgadi Fort',97,150,'critical','simulated');
