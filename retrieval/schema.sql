-- Base schema. search.py adds the optional FTS5 trigram table at build time.
PRAGMA foreign_keys=ON;
PRAGMA journal_mode=DELETE;

CREATE TABLE metadata(
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL
);

CREATE TABLE materials(
  id INTEGER PRIMARY KEY,
  stable_id TEXT NOT NULL UNIQUE,
  batch TEXT NOT NULL,
  post_shortcode TEXT NOT NULL,
  notion_url TEXT NOT NULL UNIQUE,
  source_url TEXT NOT NULL,
  post_date TEXT NOT NULL,
  media_type TEXT NOT NULL,
  title TEXT NOT NULL,
  scene TEXT NOT NULL,
  viewpoint TEXT NOT NULL,
  details TEXT NOT NULL,
  mood_text TEXT NOT NULL,
  plot_use TEXT NOT NULL,
  plot_cue TEXT NOT NULL,
  continuity_group TEXT NOT NULL,
  continuity_note TEXT NOT NULL,
  caption TEXT NOT NULL,
  source_filename TEXT NOT NULL,
  source_status TEXT NOT NULL,
  legacy_use TEXT NOT NULL,
  source_stable_id TEXT NOT NULL,
  source_post_shortcode TEXT NOT NULL,
  sequence INTEGER NOT NULL,
  close_look INTEGER NOT NULL,
  has_image INTEGER NOT NULL,
  index_tier TEXT NOT NULL,
  eligible INTEGER NOT NULL,
  UNIQUE(batch,sequence)
);

CREATE TABLE tags(
  material_id INTEGER REFERENCES materials(id),
  kind TEXT NOT NULL,
  tag TEXT NOT NULL,
  PRIMARY KEY(material_id,kind,tag)
) WITHOUT ROWID;

CREATE INDEX tags_lookup ON tags(kind,tag,material_id);
CREATE INDEX materials_scene ON materials(eligible,scene,viewpoint);
CREATE INDEX materials_group ON materials(continuity_group);
CREATE INDEX materials_post ON materials(post_shortcode,sequence);
