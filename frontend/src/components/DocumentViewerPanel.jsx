import React, { useState, useEffect, useMemo, useRef } from 'react';
import apiClient from '../api/client';
import {
  FileText,
  X,
  Search,
  Download,
  Sparkles,
  BookOpen,
  RefreshCw,
  AlertTriangle,
} from './icons';

const formatFileSize = (bytes) => {
  if (!bytes || bytes <= 0) return null;
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
};

const highlightMatches = (text, query) => {
  const needle = (query || '').trim();
  if (!needle || needle.length < 2) return text;
  const escaped = needle.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  const regex = new RegExp(`(${escaped})`, 'gi');
  const parts = text.split(regex);
  if (parts.length === 1) return text;
  return parts.map((part, i) =>
    i % 2 === 1 ? (
      <mark key={i} className="doc-viewer-mark">
        {part}
      </mark>
    ) : (
      part
    )
  );
};

const DocumentViewerPanel = ({
  open,
  activeTab,
  onTabChange,
  onClose,
  docId,
  activeChat,
  citation,
  onRegenerateSummary,
}) => {
  const [docData, setDocData] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [findQuery, setFindQuery] = useState('');
  const [highlightExcerpt, setHighlightExcerpt] = useState('');
  const [targetPage, setTargetPage] = useState(null);
  const [downloading, setDownloading] = useState(false);

  const pageRefs = useRef({});
  const scrollRef = useRef(null);

  const effectiveDocId = docId || citation?.document_id || null;

  useEffect(() => {
    if (!open || !effectiveDocId) return;

    let cancelled = false;
    setLoading(true);
    setError('');

    apiClient
      .get(`/documents/${effectiveDocId}/content`)
      .then((res) => {
        if (!cancelled) {
          setDocData(res.data);
        }
      })
      .catch((err) => {
        if (!cancelled) {
          const detail = err.response?.data?.detail;
          setError(
            typeof detail === 'string'
              ? detail
              : detail?.error?.message || 'Unable to load document content.'
          );
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [open, effectiveDocId]);

  useEffect(() => {
    // Clear stale doc state when switching to a different document
    setDocData((prev) => (prev && prev.id === effectiveDocId ? prev : null));
    setFindQuery('');
    setHighlightExcerpt('');
    setTargetPage(null);
  }, [effectiveDocId]);

  // Scroll to target page when jumping from a citation
  useEffect(() => {
    if (activeTab !== 'document' || !targetPage || !docData) return;
    const timer = setTimeout(() => {
      const el = pageRefs.current[targetPage];
      if (el) {
        el.scrollIntoView({ behavior: 'smooth', block: 'start' });
      }
    }, 60);
    return () => clearTimeout(timer);
  }, [activeTab, targetPage, docData]);

  const handleJumpToDocument = () => {
    if (citation?.page_number) {
      setTargetPage(Number(citation.page_number));
    }
    if (citation?.excerpt) {
      const snippet = citation.excerpt.trim().slice(0, 60);
      setHighlightExcerpt(snippet);
      setFindQuery(snippet.split(/\s+/).slice(0, 6).join(' '));
    }
    onTabChange('document');
  };

  const handleDownload = async () => {
    if (!effectiveDocId || downloading) return;
    setDownloading(true);
    try {
      const res = await apiClient.get(`/documents/${effectiveDocId}/download`, {
        responseType: 'blob',
      });
      const url = window.URL.createObjectURL(new Blob([res.data]));
      const link = document.createElement('a');
      link.href = url;
      link.setAttribute('download', docData?.filename || activeChat?.display_name || 'document');
      document.body.appendChild(link);
      link.click();
      link.remove();
      window.URL.revokeObjectURL(url);
    } catch {
      // Fail silently; keep UI calm
    } finally {
      setDownloading(false);
    }
  };

  const pages = docData?.pages || [];
  const filteredPages = useMemo(() => {
    const q = findQuery.trim().toLowerCase();
    if (!q || q.length < 2) return pages;
    return pages.filter((p) => (p.text || '').toLowerCase().includes(q));
  }, [pages, findQuery]);

  const displayName =
    docData?.filename ||
    citation?.doc_filename ||
    citation?.document_name ||
    activeChat?.display_name ||
    'Document';

  const summaryText =
    activeChat?.current_doc_id === effectiveDocId && activeChat?.generated_summary
      ? activeChat.generated_summary
      : docData?.summary || null;

  const summaryStatus =
    activeChat?.current_doc_id === effectiveDocId
      ? activeChat?.summary_status || (summaryText ? 'completed' : 'pending')
      : summaryText
        ? 'completed'
        : 'pending';

  const fileSize = formatFileSize(docData?.size_bytes);

  return (
    <aside
      className={`doc-viewer-panel ${open ? 'open' : 'collapsed'}`}
      role="complementary"
      aria-label="Document viewer"
    >
      {/* Panel Header */}
      <div className="doc-viewer-header">
        <div className="doc-viewer-header-info">
          <FileText className="icon-small doc-viewer-header-icon" />
          <div className="doc-viewer-header-text">
            <span className="doc-viewer-filename" title={displayName}>
              {displayName}
            </span>
            {(docData?.total_pages || fileSize) && (
              <span className="doc-viewer-meta">
                {[
                  docData?.total_pages
                    ? `${docData.total_pages} ${docData.total_pages === 1 ? 'page' : 'pages'}`
                    : null,
                  fileSize,
                ]
                  .filter(Boolean)
                  .join(' · ')}
              </span>
            )}
          </div>
        </div>
        <div className="doc-viewer-header-actions">
          {effectiveDocId && (
            <button
              type="button"
              className="rail-icon-btn"
              onClick={handleDownload}
              disabled={downloading}
              title="Download original file"
              aria-label="Download original file"
            >
              <Download className="icon-small" />
            </button>
          )}
          <button
            type="button"
            className="rail-icon-btn"
            onClick={onClose}
            title="Close viewer"
            aria-label="Close document viewer"
          >
            <X className="icon-small" />
          </button>
        </div>
      </div>

      {/* Tabs */}
      <div className="doc-viewer-tabs" role="tablist">
        <button
          type="button"
          role="tab"
          aria-selected={activeTab === 'document'}
          className={`doc-viewer-tab ${activeTab === 'document' ? 'active' : ''}`}
          onClick={() => onTabChange('document')}
        >
          <BookOpen className="icon-tiny" />
          <span>Document</span>
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={activeTab === 'summary'}
          className={`doc-viewer-tab ${activeTab === 'summary' ? 'active' : ''}`}
          onClick={() => onTabChange('summary')}
        >
          <Sparkles className="icon-tiny" />
          <span>Summary</span>
        </button>
        {citation && (
          <button
            type="button"
            role="tab"
            aria-selected={activeTab === 'source'}
            className={`doc-viewer-tab ${activeTab === 'source' ? 'active' : ''}`}
            onClick={() => onTabChange('source')}
          >
            <FileText className="icon-tiny" />
            <span>Source</span>
          </button>
        )}
      </div>

      {/* Search bar (Document tab only) */}
      {activeTab === 'document' && pages.length > 0 && (
        <div className="doc-viewer-search-bar">
          <div className="doc-viewer-search-box">
            <Search className="rail-search-icon" />
            <input
              type="text"
              className="doc-viewer-search-input"
              placeholder="Find in document..."
              value={findQuery}
              onChange={(e) => setFindQuery(e.target.value)}
            />
            {findQuery && (
              <button
                type="button"
                className="rail-search-clear"
                onClick={() => {
                  setFindQuery('');
                  setHighlightExcerpt('');
                }}
                aria-label="Clear search"
              >
                <X className="icon-tiny" />
              </button>
            )}
          </div>
          {findQuery.trim().length >= 2 && (
            <span className="doc-viewer-match-count">
              {filteredPages.length}/{pages.length}
            </span>
          )}
        </div>
      )}

      {/* Body */}
      <div className="doc-viewer-body" ref={scrollRef}>
        {activeTab === 'source' && citation ? (
          <div className="doc-viewer-source-view">
            <div className="doc-viewer-source-meta">
              <span className="doc-viewer-source-doc">{displayName}</span>
              {citation.page_number && (
                <span className="doc-viewer-page-badge">Page {citation.page_number}</span>
              )}
            </div>
            <div className="citation-excerpt-box">
              {citation.excerpt || citation.content || 'No excerpt available for this citation.'}
            </div>
            {effectiveDocId && (
              <button
                type="button"
                className="doc-viewer-jump-btn"
                onClick={handleJumpToDocument}
              >
                <BookOpen className="icon-tiny" />
                <span>
                  Open in Document{citation.page_number ? ` (Page ${citation.page_number})` : ''}
                </span>
              </button>
            )}
          </div>
        ) : !effectiveDocId ? (
          <div className="doc-viewer-empty">
            <BookOpen className="icon-large" />
            <p>Attach a document to view its exact text and summary here.</p>
          </div>
        ) : loading && !docData ? (
          <div className="doc-viewer-skeletons">
            <div className="skeleton" style={{ height: 14, width: '40%' }} />
            <div className="skeleton" style={{ height: 12, width: '100%' }} />
            <div className="skeleton" style={{ height: 12, width: '94%' }} />
            <div className="skeleton" style={{ height: 12, width: '88%' }} />
            <div className="skeleton" style={{ height: 12, width: '72%' }} />
          </div>
        ) : error ? (
          <div className="doc-viewer-empty">
            <AlertTriangle className="icon-large" style={{ color: 'var(--status-danger)' }} />
            <p>{error}</p>
            <button
              type="button"
              className="doc-overview-action"
              onClick={() => {
                setError('');
                setDocData(null);
                setLoading(true);
                apiClient
                  .get(`/documents/${effectiveDocId}/content`)
                  .then((res) => setDocData(res.data))
                  .catch(() => setError('Unable to load document content.'))
                  .finally(() => setLoading(false));
              }}
            >
              <RefreshCw className="icon-tiny" />
              Retry
            </button>
          </div>
        ) : activeTab === 'summary' ? (
          <div className="doc-viewer-summary-view">
            <div className="doc-viewer-summary-header">
              <span className="doc-viewer-section-label">Executive Summary</span>
              <span className={`doc-overview-status ${summaryStatus}`}>
                {summaryStatus === 'generating'
                  ? 'Summarizing'
                  : summaryStatus === 'completed'
                    ? 'Ready'
                    : summaryStatus === 'failed'
                      ? 'Failed'
                      : 'Queued'}
              </span>
            </div>

            {summaryStatus === 'generating' ? (
              <div className="doc-viewer-skeletons">
                <div className="skeleton" style={{ height: 13, width: '100%' }} />
                <div className="skeleton" style={{ height: 13, width: '90%' }} />
                <div className="skeleton" style={{ height: 13, width: '70%' }} />
              </div>
            ) : summaryText ? (
              <div className="doc-viewer-summary-text">{summaryText}</div>
            ) : (
              <p className="doc-viewer-muted">No summary generated yet for this document.</p>
            )}

            {onRegenerateSummary && activeChat?.current_doc_id === effectiveDocId && (
              <button
                type="button"
                className="doc-overview-action"
                onClick={onRegenerateSummary}
                style={{ alignSelf: 'flex-start' }}
              >
                <Sparkles className="icon-tiny" />
                Regenerate summary
              </button>
            )}
          </div>
        ) : filteredPages.length === 0 ? (
          <div className="doc-viewer-empty">
            <Search className="icon-large" />
            <p>
              {findQuery.trim()
                ? `No matches found for "${findQuery}".`
                : 'No extracted text available for this document.'}
            </p>
          </div>
        ) : (
          <div className="doc-viewer-pages">
            {filteredPages.map((page) => {
              const isTarget = targetPage === page.page_number;
              const needle = findQuery.trim().length >= 2 ? findQuery : highlightExcerpt;
              return (
                <section
                  key={page.page_number}
                  ref={(el) => {
                    pageRefs.current[page.page_number] = el;
                  }}
                  className={`doc-viewer-page-card ${isTarget ? 'highlighted' : ''}`}
                >
                  <div className="doc-viewer-page-header">
                    <span className="doc-viewer-page-badge">Page {page.page_number}</span>
                  </div>
                  <div className="doc-viewer-page-text">
                    {highlightMatches(page.text, needle)}
                  </div>
                </section>
              );
            })}
          </div>
        )}
      </div>
    </aside>
  );
};

export default DocumentViewerPanel;
