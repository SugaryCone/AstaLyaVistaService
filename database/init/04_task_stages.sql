CREATE TABLE stages (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name VARCHAR(255) NOT NULL
);

INSERT INTO stages (name) VALUES
    ('Analysis'),
    ('Design'),
    ('Development'),
    ('Testing'),
    ('Deployment');

ALTER TABLE tasks ADD COLUMN stage_id BIGINT REFERENCES stages(id);
CREATE INDEX tasks_stage_id_idx ON tasks (stage_id);
