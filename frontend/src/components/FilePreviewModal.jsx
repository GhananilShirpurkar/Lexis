import React, { useState, useEffect, useRef } from 'react';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import rehypeSanitize from 'rehype-sanitize';
import { renderAsync } from 'docx-preview';
import * as XLSX from 'xlsx';
import apiClient from '../api/client';
import {
  FileText,
  FileSpreadsheet,
  FileCode,
  X,
  Download,
  Trash2,
  MessageSquare,
  BookOpen,
  Sparkles,
  Loader2,
  AlertTriangle,
} from './icons';

const getExtension = (filename = '') => {
  const idx = filename.lastIndexOf('.');
  return idx >= 0 ? filename.slice(idx).toLowerCase() : '';
};

const formatBytes = (bytes) => {
  if (!bytes || bytes <= 0) return '0 B';
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
};

const formatDate = (dateStr) => {
  if (!dateStr) return 'N/A';
  const d = new Date(dateStr);
  if (Number.isNaN(d.getTime())) return 'N/A';
  return d.toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' });
};

const getFileIcon = (ext) => {
  if (['.xlsx', '.xls'].includes(ext)) return <FileSpreadsheet className="icon doc-viewer-header-icon" />;
  if (['.html', '.htm', '.md'].includes(ext)) return <FileCode className="icon doc-viewer-header-icon" />;
  return <FileText className="icon doc-viewer-header-icon" />;
};

const FilePreviewModal = ({ doc, onClose, onDownload, onDelete, onQuery }) => {
  const ext = getExtension(doc?.filename);
  const [activeTab, setActiveTab] = useState('preview'); // 'preview' | 'summary'
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [mode, setMode] = useState(null); // 'pdf' | 'docx' | 'xlsx' | 'md' | 'html' | 'txt' | 'pages'
  const [pdfUrl, setPdfUrl] = useState(null);
  const [textContent, setTextContent] = useState('');
  const [sheets, setSheets] = useState([]);
  const [activeSheetIdx, setActiveSheetIdx] = useState(0);
  const [fallbackPages, setFallbackPages] = useState([]);
  const [fallbackNotice, setFallbackNotice] = useState('');

  const docxContainerRef = useRef(null);
  const docxBufferRef = useRef(null);

  useEffect(() => {
    const onKeyDown = (e) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [onClose]);

  useEffect(() => {
    if (!doc) return;

    let cancelled = false;
    let createdObjectUrl = null;

    const reset = () => {
      setLoading(true);
      setError('');
      setMode(null);
      setPdfUrl(null);
      setTextContent('');
      setSheets([]);
      setActiveSheetIdx(0);
      setFallbackPages([]);
      setFallbackNotice('');
      docxBufferRef.current = null;
    };

    const loadPagesFallback = async (notice) => {
      try {
        const contentRes = await apiClient.get(`/documents/${doc.id}/content`);
        if (cancelled) return;
        const pages = contentRes.data?.pages || [];
        if (pages.length > 0) {
          setFallbackPages(pages);
          setFallbackNotice(notice);
          setMode('pages');
        } else {
          setError('No previewable content is available for this file. Use Download to open it locally.');
        }
      } catch {
        if (!cancelled) {
          setError('Unable to load document preview. Use Download to open the original file.');
        }
      }
    };

    const loadDocument = async () => {
      reset();

      // Legacy binary Office formats (.doc, .ppt) & .pptx render slide/page text cleanly with download option
      if (['.doc', '.ppt', '.pptx'].includes(ext)) {
        const label = ext === '.doc' ? 'Legacy .doc' : `Presentation (${ext})`;
        await loadPagesFallback(`${label} files show extracted slides/pages here. Download the original for full native formatting.`);
        if (!cancelled) setLoading(false);
        return;
      }

      try {
        const res = await apiClient.get(`/documents/${doc.id}/file`, {
          responseType: 'arraybuffer',
        });
        if (cancelled) return;

        const buffer = res.data;

        if (ext === '.pdf') {
          const blob = new Blob([buffer], { type: 'application/pdf' });
          createdObjectUrl = URL.createObjectURL(blob);
          setPdfUrl(createdObjectUrl);
          setMode('pdf');
        } else if (ext === '.docx') {
          docxBufferRef.current = buffer;
          setMode('docx');
        } else if (ext === '.xlsx' || ext === '.xls') {
          const workbook = XLSX.read(buffer, { type: 'array' });
          const parsedSheets = workbook.SheetNames.map((name) => {
            const ws = workbook.Sheets[name];
            const rows = XLSX.utils.sheet_to_json(ws, { header: 1, defval: '' });
            return { name, rows };
          });
          setSheets(parsedSheets);
          setActiveSheetIdx(0);
          setMode('xlsx');
        } else if (ext === '.md') {
          const text = new TextDecoder('utf-8').decode(buffer);
          setTextContent(text);
          setMode('md');
        } else if (ext === '.html' || ext === '.htm') {
          const html = new TextDecoder('utf-8').decode(buffer);
          setTextContent(html);
          setMode('html');
        } else {
          const text = new TextDecoder('utf-8').decode(buffer);
          setTextContent(text);
          setMode('txt');
        }
      } catch {
        if (!cancelled) {
          await loadPagesFallback('Original file is unavailable in storage — showing indexed text instead.');
        }
      } finally {
        if (!cancelled) setLoading(false);
      }
    };

    loadDocument();

    return () => {
      cancelled = true;
      if (createdObjectUrl) {
        URL.revokeObjectURL(createdObjectUrl);
      }
    };
  }, [doc?.id, ext]);

  // Render DOCX once the container div is mounted
  useEffect(() => {
    if (activeTab !== 'preview' || mode !== 'docx' || !docxBufferRef.current || !docxContainerRef.current) {
      return;
    }
    const container = docxContainerRef.current;
    container.innerHTML = '';
    let cancelled = false;

    renderAsync(docxBufferRef.current, container, undefined, {
      className: 'lexis-docx',
      inWrapper: true,
      ignoreWidth: false,
      ignoreHeight: false,
      breakPages: true,
      useBase64URL: true,
    }).catch(() => {
      if (!cancelled) {
        setError('Could not render this DOCX file. Use Download to open it in Word.');
      }
    });

    return () => {
      cancelled = true;
    };
  }, [activeTab, mode, loading]);

  if (!doc) return null;

  const currentSheet = sheets[activeSheetIdx] || null;
  const maxCols = currentSheet
    ? currentSheet.rows.reduce((max, row) => Math.max(max, row.length), 0)
    : 0;

  return (
    <div className="modal-backdrop file-viewer-backdrop" onClick={onClose}>
      <div
        className="file-viewer-modal"
        role="dialog"
        aria-modal="true"
        aria-label={`Preview ${doc.filename}`}
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header */}
        <div className="file-viewer-header">
          <div className="file-viewer-title-group">
            {getFileIcon(ext)}
            <div style={{ minWidth: 0 }}>
              <h3 className="file-viewer-title" title={doc.filename}>
                {doc.filename}
              </h3>
              <span className="file-viewer-subtitle">
                {[ext ? ext.slice(1).toUpperCase() : 'FILE', formatBytes(doc.size_bytes), formatDate(doc.uploaded_at)].join(' · ')}
              </span>
            </div>
          </div>

          <div className="file-viewer-tabs" role="tablist">
            <button
              type="button"
              role="tab"
              aria-selected={activeTab === 'preview'}
              className={`doc-viewer-tab ${activeTab === 'preview' ? 'active' : ''}`}
              onClick={() => setActiveTab('preview')}
            >
              <BookOpen className="icon-tiny" />
              <span>Document</span>
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={activeTab === 'summary'}
              className={`doc-viewer-tab ${activeTab === 'summary' ? 'active' : ''}`}
              onClick={() => setActiveTab('summary')}
            >
              <Sparkles className="icon-tiny" />
              <span>Summary</span>
            </button>
          </div>

          <div className="file-viewer-actions">
            <button
              type="button"
              className="file-viewer-btn primary"
              onClick={(e) => {
                onClose();
                onQuery(doc, e);
              }}
            >
              <MessageSquare className="icon-tiny" />
              <span>Query</span>
            </button>
            <button
              type="button"
              className="rail-icon-btn"
              onClick={(e) => onDownload(doc, e)}
              title="Download original"
              aria-label="Download original"
            >
              <Download className="icon-small" />
            </button>
            <button
              type="button"
              className="rail-icon-btn"
              onClick={(e) => {
                onClose();
                onDelete(doc, e);
              }}
              title="Delete document"
              aria-label="Delete document"
            >
              <Trash2 className="icon-small" />
            </button>
            <button
              type="button"
              className="rail-icon-btn"
              onClick={onClose}
              title="Close viewer (Esc)"
              aria-label="Close document viewer"
            >
              <X className="icon-small" />
            </button>
          </div>
        </div>

        {/* Body */}
        <div className="file-viewer-body">
          {activeTab === 'summary' ? (
            <div className="file-viewer-summary-wrap">
              <div className="file-viewer-meta-grid">
                <div className="file-viewer-meta-cell">
                  <span className="file-viewer-meta-label">File size</span>
                  <span className="file-viewer-meta-val">{formatBytes(doc.size_bytes)}</span>
                </div>
                <div className="file-viewer-meta-cell">
                  <span className="file-viewer-meta-label">Uploaded</span>
                  <span className="file-viewer-meta-val">{formatDate(doc.uploaded_at)}</span>
                </div>
                <div className="file-viewer-meta-cell">
                  <span className="file-viewer-meta-label">Index status</span>
                  <span className="file-viewer-meta-val ok">Vector indexed</span>
                </div>
                <div className="file-viewer-meta-cell">
                  <span className="file-viewer-meta-label">Expires</span>
                  <span className="file-viewer-meta-val">{formatDate(doc.expiry_at)}</span>
                </div>
              </div>

              <div className="doc-viewer-summary-text">
                {doc.summary || 'No summary available for this document.'}
              </div>
            </div>
          ) : loading ? (
            <div className="file-viewer-loading">
              <Loader2 className="icon-large animate-spin" />
              <span>Loading document...</span>
            </div>
          ) : error ? (
            <div className="file-viewer-loading">
              <AlertTriangle className="icon-large" style={{ color: 'var(--status-danger)' }} />
              <span>{error}</span>
              <button type="button" className="doc-viewer-jump-btn" onClick={(e) => onDownload(doc, e)}>
                <Download className="icon-tiny" />
                <span>Download original</span>
              </button>
            </div>
          ) : mode === 'pdf' && pdfUrl ? (
            <iframe className="file-viewer-frame" src={pdfUrl} title={doc.filename} />
          ) : mode === 'docx' ? (
            <div className="file-viewer-docx-scroll">
              <div ref={docxContainerRef} className="file-viewer-docx-host" />
            </div>
          ) : mode === 'xlsx' ? (
            <div className="file-viewer-xlsx-wrap">
              {sheets.length > 1 && (
                <div className="file-viewer-sheet-tabs">
                  {sheets.map((s, idx) => (
                    <button
                      key={s.name}
                      type="button"
                      className={`doc-viewer-tab ${idx === activeSheetIdx ? 'active' : ''}`}
                      onClick={() => setActiveSheetIdx(idx)}
                    >
                      {s.name}
                    </button>
                  ))}
                </div>
              )}
              <div className="file-viewer-table-scroll">
                {currentSheet && currentSheet.rows.length > 0 ? (
                  <table className="file-viewer-table">
                    <tbody>
                      {currentSheet.rows.map((row, rIdx) => (
                        <tr key={rIdx}>
                          <td className="file-viewer-row-num">{rIdx + 1}</td>
                          {Array.from({ length: maxCols }).map((_, cIdx) => {
                            const Tag = rIdx === 0 ? 'th' : 'td';
                            return <Tag key={cIdx}>{row[cIdx] !== undefined ? String(row[cIdx]) : ''}</Tag>;
                          })}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                ) : (
                  <div className="file-viewer-loading">This sheet is empty.</div>
                )}
              </div>
            </div>
          ) : mode === 'md' ? (
            <div className="file-viewer-prose-scroll">
              <article className="file-viewer-markdown">
                <ReactMarkdown remarkPlugins={[remarkGfm]} rehypePlugins={[rehypeSanitize]}>
                  {textContent}
                </ReactMarkdown>
              </article>
            </div>
          ) : mode === 'html' ? (
            <iframe
              className="file-viewer-frame html-frame"
              sandbox=""
              srcDoc={textContent}
              title={doc.filename}
            />
          ) : mode === 'txt' ? (
            <div className="file-viewer-prose-scroll">
              <pre className="file-viewer-text">{textContent}</pre>
            </div>
          ) : mode === 'pages' ? (
            <div className="file-viewer-prose-scroll">
              {fallbackNotice && (
                <div className="file-viewer-notice">
                  <span>{fallbackNotice}</span>
                  <button type="button" className="doc-overview-action" onClick={(e) => onDownload(doc, e)}>
                    <Download className="icon-tiny" />
                    Download
                  </button>
                </div>
              )}
              <div className="doc-viewer-pages" style={{ maxWidth: 860, margin: '0 auto' }}>
                {fallbackPages.map((p) => (
                  <section key={p.page_number} className="doc-viewer-page-card">
                    <div className="doc-viewer-page-header">
                      <span className="doc-viewer-page-badge">
                        {ext === '.pptx' || ext === '.ppt' ? `Slide ${p.page_number}` : `Page ${p.page_number}`}
                      </span>
                    </div>
                    <div className="doc-viewer-page-text">{p.text}</div>
                  </section>
                ))}
              </div>
            </div>
          ) : null}
        </div>
      </div>
    </div>
  );
};

export default FilePreviewModal;
