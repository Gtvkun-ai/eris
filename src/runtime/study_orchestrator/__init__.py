# -*- coding: utf-8 -*-
"""Eris Study Orchestrator — Shared Blackboard + Fast/Medium/Slow Learning Loops."""
from .async_jobs import StudyBackgroundManager
from .blackboard import StudyBlackboard
from .conductor import StudyConductor
from .doc_ingestor import (
    DocAnchor,
    IngestedDocument,
    find_quote_page_in_pdf,
    get_pdf_nearby_map,
    get_pdf_page_text,
    ingest_document,
    scan_document_structure,
)
from .notebook_writer import render_living_notebook_markdown, save_living_notebook
from .synthesizer import MultiSourceSynthesizer, SourceItem, fetch_source, split_raw_sources
from .visual_splitter import VisualSplitResult, split_visual_blocks
from .worker_pipeline import StudyWorkerPipeline

__all__ = [
    "DocAnchor",
    "IngestedDocument",
    "MultiSourceSynthesizer",
    "SourceItem",
    "StudyBackgroundManager",
    "StudyBlackboard",
    "StudyConductor",
    "StudyWorkerPipeline",
    "VisualSplitResult",
    "fetch_source",
    "ingest_document",
    "render_living_notebook_markdown",
    "save_living_notebook",
    "scan_document_structure",
    "split_raw_sources",
    "split_visual_blocks",
]
