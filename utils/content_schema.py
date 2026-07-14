from __future__ import annotations

import sqlite3

from utils.app_auth import DB_PATH


def init_content_schema() -> None:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS content_works (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                owner_id INTEGER NOT NULL,
                account_id INTEGER NOT NULL,
                platform TEXT NOT NULL DEFAULT 'douyin',
                platform_item_id TEXT NOT NULL,
                title TEXT,
                cover_url TEXT,
                share_url TEXT,
                content_type TEXT,
                publish_time DATETIME,
                status_code TEXT,
                status_text TEXT,
                play_count INTEGER,
                like_count INTEGER,
                comment_count INTEGER,
                share_count INTEGER,
                collect_count INTEGER,
                raw_metrics_json TEXT,
                raw_item_json TEXT,
                last_synced_at DATETIME,
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                updated_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(account_id, platform, platform_item_id)
            )
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_content_works_owner_account
            ON content_works(owner_id, account_id, publish_time DESC)
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_content_works_owner_synced
            ON content_works(owner_id, last_synced_at DESC)
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS content_sync_jobs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                owner_id INTEGER NOT NULL,
                account_id INTEGER NOT NULL,
                platform TEXT NOT NULL DEFAULT 'douyin',
                status TEXT NOT NULL,
                message TEXT,
                requested_limit INTEGER DEFAULT 20,
                fetched_count INTEGER DEFAULT 0,
                started_at DATETIME,
                finished_at DATETIME,
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_content_sync_jobs_account
            ON content_sync_jobs(account_id, created_at DESC)
            """
        )
        conn.commit()
