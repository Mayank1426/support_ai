"""
SupportDeskAI - Knowledge Base Models
-------------------------------------
Stores support articles and chunked text passages for Custom RAG retrieval.
"""

from datetime import datetime
from app.extensions import db


class KBArticle(db.Model):
    __tablename__ = "kb_articles"

    id = db.Column(db.Integer, primary_key=True)
    article_id = db.Column(db.String(32), unique=True, index=True, nullable=False)  # e.g. KB-101
    title = db.Column(db.String(255), nullable=False)
    category = db.Column(db.String(50), nullable=False, index=True)
    content = db.Column(db.Text, nullable=False)
    is_active = db.Column(db.Boolean, default=True, server_default="1", nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    chunks = db.relationship(
        "KBChunk",
        back_populates="article",
        cascade="all, delete-orphan",
        order_by="KBChunk.chunk_index.asc()",
    )

    def __repr__(self) -> str:
        return f"<KBArticle {self.article_id}: {self.title}>"


class KBChunk(db.Model):
    __tablename__ = "kb_chunks"

    id = db.Column(db.Integer, primary_key=True)
    article_id = db.Column(db.Integer, db.ForeignKey("kb_articles.id"), nullable=False, index=True)
    section_title = db.Column(db.String(255), nullable=True)
    chunk_text = db.Column(db.Text, nullable=False)
    chunk_index = db.Column(db.Integer, default=0, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    article = db.relationship("KBArticle", back_populates="chunks")

    def __repr__(self) -> str:
        return f"<KBChunk id={self.id} article_id={self.article_id} idx={self.chunk_index}>"
