import React, { useState, useEffect, useRef } from 'react';
import { useLocation } from 'react-router-dom';
import { useAuth } from '../context/AuthContext';
import { useToast } from '../context/ToastContext';
import { optimisticUpdate } from '../utils/optimistic';
import apiClient from '../api/client';
import { motion } from 'motion/react';
import { 
  Plus, MessageSquare, Paperclip, ArrowRight, Upload, X, Pencil,
  FileText, AlertTriangle, Trash2, CheckCircle, ChevronRight,
  Globe, ExternalLink, FolderPlus, Folder, ChevronDown, Sparkles, LexisLogo,
  Search, BookOpen
} from '../components/icons';

import AppShell from '../components/AppShell';
import AlertsDropdown from '../components/AlertsDropdown';
import ModelSelector from '../components/ModelSelector';
import SidebarNudgeBanner from '../components/SidebarNudgeBanner';
import MessageContent from '../components/MessageContent';
import DocumentViewerPanel from '../components/DocumentViewerPanel';

const FormattedMessage = ({ content, citations, onCitationClick }) => {
  return (
    <MessageContent
      content={content}
      citations={citations}
      onCitationClick={onCitationClick}
    />
  );
};

const getChatTitle = (chat) => {
  if (!chat) return 'New Chat';
  return chat.user_edited_title || chat.generated_title || chat.display_name || chat.title || 'New Chat';
};

const DocumentOverview = ({ activeChat, onRegenerate }) => {
  const [isCollapsed, setIsCollapsed] = useState(false);
  const status = activeChat.summary_status || 'pending';
  const summary = activeChat.generated_summary;
  const title = activeChat.generated_title;

  if (status === 'not_applicable') return null;

  return (
    <div className="doc-overview-card">
      <div className="doc-overview-header" onClick={() => setIsCollapsed(!isCollapsed)}>
        <div className="doc-overview-title-row">
          <div className="doc-overview-icon">
            <FileText className="icon-small" />
          </div>
          <div style={{ minWidth: 0 }}>
            <div className="doc-overview-title">Document Overview</div>
            {title && (
              <div className="doc-overview-subtitle">{title}</div>
            )}
          </div>
        </div>

        <div style={{ display: 'flex', alignItems: 'center', gap: '8px', flexShrink: 0 }} onClick={e => e.stopPropagation()}>
          {status === 'generating' && (
            <span className="doc-overview-status generating">
              <span className="pulse-dot" style={{ width: 6, height: 6, borderRadius: '50%', backgroundColor: 'currentColor' }} />
              Summarizing
            </span>
          )}
          {status === 'completed' && (
            <span className="doc-overview-status completed">Ready</span>
          )}
          {status === 'failed' && (
            <span className="doc-overview-status failed">Failed</span>
          )}
          {status === 'pending' && (
            <span className="doc-overview-status pending">Queued</span>
          )}

          <button
            type="button"
            className="rail-icon-btn"
            onClick={() => setIsCollapsed(!isCollapsed)}
            aria-label={isCollapsed ? 'Expand summary' : 'Collapse summary'}
          >
            {isCollapsed ? <ChevronRight className="icon-small" /> : <ChevronDown className="icon-small" />}
          </button>
        </div>
      </div>

      {!isCollapsed && (
        <div className="doc-overview-body">
          {status === 'generating' && (
            <div style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
              <div className="skeleton" style={{ height: '13px', width: '100%' }} />
              <div className="skeleton" style={{ height: '13px', width: '85%' }} />
              <div className="skeleton" style={{ height: '13px', width: '60%' }} />
            </div>
          )}
          {status === 'pending' && (
            <div style={{ color: 'var(--text-tertiary)' }}>
              Summary queued and starting shortly...
            </div>
          )}
          {status === 'failed' && (
            <div style={{ display: 'flex', flexDirection: 'column', gap: '10px' }}>
              <div style={{ color: 'var(--status-danger)' }}>
                {summary || 'An error occurred while generating the document overview summary.'}
              </div>
              <button type="button" className="doc-overview-action" style={{ alignSelf: 'flex-start' }} onClick={onRegenerate}>
                <Sparkles className="icon-tiny" />
                Retry summary
              </button>
            </div>
          )}
          {status === 'completed' && (
            <>
              <div style={{ whiteSpace: 'pre-wrap' }}>{summary}</div>
              <div className="doc-overview-footer">
                <span>Generated from document themes</span>
                <button
                  type="button"
                  className="doc-overview-action"
                  onClick={(e) => { e.stopPropagation(); onRegenerate(); }}
                  title="Regenerate summary and chat title"
                >
                  <Sparkles className="icon-tiny" />
                  Regenerate
                </button>
              </div>
            </>
          )}
        </div>
      )}
    </div>
  );
};

const SAMPLE_CORPORA = [
  {
    id: 'infra_spec',
    category: 'System Architecture',
    filename: '2025_distributed_consensus_spec.txt',
    title: 'Distributed Consensus & Replication Spec',
    question: 'What are the primary failure recovery guarantees and latency targets across secondary cluster regions?',
    content: `LEXIS SYSTEMS ARCHITECTURE SPECIFICATION v4.2
Document: Distributed Consensus & Multi-Region State Machine Replication
Author: Core Infrastructure Group
Classification: Technical Architecture

1. EXECUTIVE SUMMARY & OVERVIEW
This specification defines the multi-region consensus protocol, raft state replication topology, and cross-zone disaster recovery invariants for the Lexis distributed indexing cluster. The cluster operates across three primary cloud regions (us-east-1, us-west-2, eu-west-1) maintaining serialized snapshot guarantees under network partition scenarios.

2. CONSENSUS & REPLICATION TOPOLOGY
The cluster utilizes an optimized Raft implementation augmented with pipelined leader heartbeats and pre-vote candidate verification. Quorum requires a majority of (N/2 + 1) active replicas across distinct availability zones.
- Write Latency Target: p95 < 14ms for single-region consensus commits; p99 < 32ms under cross-region quorum mode.
- Read Consistency: Strongly consistent reads execute via leader leases with read-index verification. Monotonic sequence counters prevent stale cache ingestion.

3. FAILURE RECOVERY & FAILOVER GUARANTEES
In the event of sudden primary node failure or regional network partition:
- Election Timeout: Randomized election window is set strictly between 150ms and 300ms to avoid split-vote oscillations.
- Failover Convergence: Secondary region failover completes in < 450ms. State recovery guarantees zero data loss (RPO = 0) for all acknowledged write transactions prior to the partition.
- Split-Brain Mitigation: Strict majority fencing ensures partitioned minority partitions transition to read-only follower states within 200ms of heartbeat loss.
- Disaster Recovery RTO: In catastrophic multi-datacenter degradation, regional cold standby clusters rehydrate snapshot states within 120 seconds.

4. TENANT ISOLATION & STORAGE ENCRYPTION
Every document corpus and vector chunk partition is stored in cryptographically isolated tenant namespaces. Data at rest is encrypted using customer-managed envelope keys rotated every 90 days.`
  },
  {
    id: 'enterprise_msa',
    category: 'Legal & Compliance',
    filename: 'enterprise_master_services_agreement.txt',
    title: 'Enterprise Master Services Agreement',
    question: 'What indemnification caps and liability exceptions are defined for data security incidents?',
    content: `MASTER SERVICES AGREEMENT (STANDARD ENTERPRISE TERMS)
Effective Date: March 1, 2025
Parties: Lexis Intelligence Technologies, Inc. ("Provider") and Customer ("Client")

SECTION 8: CONFIDENTIALITY AND DATA PROTECTION
8.1 Confidential Information. Each party acknowledges that during the term of this Agreement, it may have access to proprietary technical, operational, and commercial data. Each party agrees to hold all such information in strict confidence.
8.2 Security Controls and Incident Response. Provider shall maintain administrative, physical, and technical safeguards designed to protect the security and confidentiality of Client Data. In the event of a verified Security Incident involving unauthorized exposure of Client Personal Data, Provider shall notify Client within twenty-four (24) hours of confirmation.

SECTION 11: LIMITATION OF LIABILITY
11.1 General Cap. Except as provided in Section 11.2, neither party's aggregate liability arising out of or related to this Agreement shall exceed the total fees paid or payable by Client in the twelve (12) months preceding the incident giving rise to liability.
11.2 Supercap for Data Security Incidents. In the case of a direct Security Incident resulting from gross negligence or willful misconduct of Provider that compromises Client Data, the aggregate liability cap shall be expanded to three times (3x) the fees paid by Client in the preceding twelve (12) months ("Supercap").
11.3 Exclusions. In no event shall either party be liable for any indirect, incidental, punitive, or consequential damages, including loss of business profits or goodwill, regardless of whether advised of the possibility of such damages.

SECTION 14: GOVERNING LAW AND JURISDICTION
This Agreement shall be governed by and construed in accordance with the laws of the State of Delaware, without giving effect to conflict of laws principles.`
  }
];

const groupChatsByPeriod = (chatList) => {
  const groups = {
    today: [],
    yesterday: [],
    previous7Days: [],
    older: []
  };

  const now = new Date();
  const startOfToday = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime();
  const startOfYesterday = startOfToday - 86400000;
  const startOf7Days = startOfToday - 7 * 86400000;

  chatList.forEach(chat => {
    if (!chat.created_at) {
      groups.today.push(chat);
      return;
    }
    const t = new Date(chat.created_at).getTime();
    if (t >= startOfToday) {
      groups.today.push(chat);
    } else if (t >= startOfYesterday) {
      groups.yesterday.push(chat);
    } else if (t >= startOf7Days) {
      groups.previous7Days.push(chat);
    } else {
      groups.older.push(chat);
    }
  });

  return [
    { title: 'Today', items: groups.today },
    { title: 'Yesterday', items: groups.yesterday },
    { title: 'Previous 7 Days', items: groups.previous7Days },
    { title: 'Older', items: groups.older }
  ].filter(g => g.items.length > 0);
};

const Dashboard = () => {
  const { user, token } = useAuth();
  const { toast } = useToast();

  // Document type detection helper
  const getChatDocType = (chat) => {
    if (!chat) return null;
    const str = (chat.doc_filename || chat.document_name || chat.filename || chat.display_name || chat.title || '').toLowerCase();
    if (str.endsWith('.pdf') || chat.doc_type === 'pdf') return 'PDF';
    if (str.endsWith('.docx') || str.endsWith('.doc') || chat.doc_type === 'docx') return 'DOCX';
    if (str.endsWith('.txt') || chat.doc_type === 'txt') return 'TXT';
    if (str.endsWith('.md')) return 'MD';
    if (chat.current_doc_id) return 'DOC';
    return null;
  };

  // Enhanced relative time helper (avoids raw slashes)
  const formatRelativeTime = (dateStr) => {
    if (!dateStr) return '';
    const diff = Date.now() - new Date(dateStr).getTime();
    const mins = Math.floor(diff / 60000);
    if (mins < 1) return 'just now';
    if (mins < 60) return `${mins}m ago`;
    const hrs = Math.floor(mins / 60);
    if (hrs < 24) return `${hrs}h ago`;
    const days = Math.floor(hrs / 24);
    if (days === 1) return 'Yesterday';
    if (days < 7) return `${days}d ago`;
    const d = new Date(dateStr);
    return d.toLocaleDateString(undefined, { month: 'short', day: 'numeric' });
  };

  // Core data states
  const [chats, setChats] = useState([]);
  const [activeChat, setActiveChat] = useState(null);
  const [sidebarSearchQuery, setSidebarSearchQuery] = useState('');
  const sidebarSearchInputRef = useRef(null);
  const [messages, setMessages] = useState([]);
  const [citations, setCitations] = useState([]);
  const [notifications, setNotifications] = useState([]);

  // Workspace states
  const [workspaces, setWorkspaces] = useState([]);
  const [collapsedWorkspaces, setCollapsedWorkspaces] = useState(new Set());
  const [showCreateWorkspaceModal, setShowCreateWorkspaceModal] = useState(false);
  const [showEditWorkspaceModal, setShowEditWorkspaceModal] = useState(null);
  const [workspaceName, setWorkspaceName] = useState('');
  const [selectedChatIds, setSelectedChatIds] = useState([]);
  const [isSubmittingWorkspace, setIsSubmittingWorkspace] = useState(false);

  // New session upload modal state
  const [showNewSessionModal, setShowNewSessionModal] = useState(false);
  const [newSessionDragging, setNewSessionDragging] = useState(false);
  const [isHeroDragging, setIsHeroDragging] = useState(false);

  // Sidebar inline rename state
  const [renamingChatId, setRenamingChatId] = useState(null);
  const [renamingValue, setRenamingValue] = useState('');

  // Right panel citation state
  const [citationPanel, setCitationPanel] = useState(null); // null or citation object
  const [citationExplain, setCitationExplain] = useState(null); // retrieval explain data for clicked citation
  const [docViewerOpen, setDocViewerOpen] = useState(false);
  const [docViewerTab, setDocViewerTab] = useState('document'); // 'document' | 'summary' | 'source'

  const openCitationViewer = async (cit) => {
    setCitationPanel(cit);
    setDocViewerTab('source');
    setDocViewerOpen(true);

    // Fetch retrieval explain data for this citation's document
    if (cit?.document_id && activeChat?.id) {
      try {
        const res = await apiClient.get(`/retrieval/explain`, {
          params: {
            doc_id: cit.document_id,
            query: queryText,
            top_k: 10,
          },
        });
        // Find the matching chunk by page number
        const chunks = res.data.chunks || [];
        const matchingChunk = chunks.find(c => c.page_label == cit.page_number) || chunks[0];
        setCitationExplain(matchingChunk || null);
      } catch (err) {
        console.warn('Could not fetch retrieval explain data:', err);
        setCitationExplain(null);
      }
    }
  };

  const toggleDocViewer = () => {
    if (docViewerOpen) {
      setDocViewerOpen(false);
    } else {
      if (docViewerTab === 'source' && !citationPanel) {
        setDocViewerTab('document');
      }
      setDocViewerOpen(true);
    }
  };

  // Form states
  const [queryText, setQueryText] = useState('');
  const [provider, setProvider] = useState(() => {
    const saved = localStorage.getItem('lexis_selected_model');
    return 'gemini';
  });

  // Upload state
  const [isUploading, setIsUploading] = useState(false);
  const [uploadError, setUploadError] = useState('');
  const [uploadSuccess, setUploadSuccess] = useState('');
  
  // Streaming state
  const [isGenerating, setIsGenerating] = useState(false);
  const [streamedResponse, setStreamedResponse] = useState('');
  
  // UI states
  const [showNotifications, setShowNotifications] = useState(false);
  const [sidebarOpen, setSidebarOpen] = useState(true);

  // Web search state
  const [webSearchEnabled, setWebSearchEnabled] = useState(false);
  const [webSourcesMap, setWebSourcesMap] = useState({});  // msgIndex -> web_sources[]
  const [webSearchCount, setWebSearchCount] = useState(0);
  const [retrievalMetaMap, setRetrievalMetaMap] = useState({}); // msgId -> retrieval telemetry
  const [cacheMetaMap, setCacheMetaMap] = useState({}); // msgId -> semantic cache telemetry
  const [activeQueryPlan, setActiveQueryPlan] = useState(null); // live plan while streaming
  const [queryPlanMap, setQueryPlanMap] = useState({}); // msgId -> query plan
  const [expandedPlanIds, setExpandedPlanIds] = useState(new Set());

  // Sizing & density states
  const [fontSize, setFontSize] = useState('medium');
  const [density, setDensity] = useState('comfortable');

  // DOM Refs for target shake animations
  const fileInputRef = useRef(null);
  const newSessionFileInputRef = useRef(null);
  const messagesEndRef = useRef(null);
  const newChatBtnRef = useRef(null);
  const sidebarSessionListRef = useRef(null);
  const alertsDropdownRef = useRef(null);
  const textareaRef = useRef(null);
  const uploadTimerRef = useRef(null);

  const showUploadSuccess = (msg) => {
    if (uploadTimerRef.current) clearTimeout(uploadTimerRef.current);
    setUploadError('');
    setUploadSuccess(msg);
    uploadTimerRef.current = setTimeout(() => {
      setUploadSuccess('');
    }, 6000);
  };

  const showUploadError = (msg) => {
    if (uploadTimerRef.current) clearTimeout(uploadTimerRef.current);
    setUploadSuccess('');
    setUploadError(msg);
    uploadTimerRef.current = setTimeout(() => {
      setUploadError('');
    }, 8000);
  };

  const clearUploadStatus = () => {
    if (uploadTimerRef.current) clearTimeout(uploadTimerRef.current);
    setUploadError('');
    setUploadSuccess('');
  };

  useEffect(() => {
    return () => {
      if (uploadTimerRef.current) clearTimeout(uploadTimerRef.current);
    };
  }, []);

  // Auto-expand query textarea on input / newline
  useEffect(() => {
    if (textareaRef.current) {
      textareaRef.current.style.height = 'auto';
      textareaRef.current.style.height = `${Math.min(textareaRef.current.scrollHeight, 160)}px`;
    }
  }, [queryText]);

  const location = useLocation();

  useEffect(() => {
    if (location.state?.openSidebar) {
      setSidebarOpen(true);
    }
  }, [location.state]);

  // Load initial data
  useEffect(() => {
    fetchChats();
    fetchNotifications();
    fetchWorkspaces();
    fetchSettings();
  }, []);

  // Auto-scroll chat
  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages, streamedResponse]);

  // Handle mobile screen resize auto-collapsing sidebar
  useEffect(() => {
    const handleResize = () => {
      if (window.innerWidth < 768) {
        setSidebarOpen(false);
      } else {
        setSidebarOpen(true);
      }
    };
    handleResize(); // run initially
    window.addEventListener('resize', handleResize);
    return () => window.removeEventListener('resize', handleResize);
  }, []);

  // SSE Event Listener for Active Chat Summary & Status Updates
  useEffect(() => {
    if (!activeChat || !activeChat.id || !activeChat.current_doc_id) return;
    
    let isSubscribed = true;
    let controller = new AbortController();
    
    const connectToEvents = async () => {
      try {
        const response = await fetch(`/api/chats/${activeChat.id}/events`, {
          signal: controller.signal,
          headers: {
            'Authorization': `Bearer ${token}`
          }
        });
        
        if (!response.ok) {
          throw new Error('Failed to subscribe to chat events');
        }
        
        const reader = response.body.getReader();
        const decoder = new TextDecoder('utf-8');
        let buffer = '';
        
        while (isSubscribed) {
          const { value, done } = await reader.read();
          if (done) break;
          
          buffer += decoder.decode(value, { stream: true });
          const lines = buffer.split('\n');
          // Save the last partial line back to the buffer
          buffer = lines.pop() || '';
          
          for (const line of lines) {
            const trimmed = line.trim();
            if (trimmed.startsWith('data: ')) {
              try {
                const eventData = JSON.parse(trimmed.substring(6));
                if (eventData.type === 'summary_ready' || eventData.type === 'initial') {
                  if (!isSubscribed) break;
                  
                  // Update activeChat summary and title fields in state
                  setActiveChat(prev => {
                    if (!prev || prev.id !== activeChat.id) return prev;
                    return {
                      ...prev,
                      summary_status: eventData.summary_status,
                      generated_summary: eventData.generated_summary,
                      generated_title: eventData.generated_title
                    };
                  });
                  
                  // Also update it in the sidebar list of chats
                  setChats(prevChats => 
                    prevChats.map(c => 
                      c.id === activeChat.id 
                        ? {
                            ...c,
                            summary_status: eventData.summary_status,
                            generated_summary: eventData.generated_summary,
                            generated_title: eventData.generated_title
                          }
                        : c
                    )
                  );
                }
              } catch (e) {
                console.error('Error parsing SSE event data:', e);
              }
            }
          }
        }
      } catch (err) {
        if (err.name !== 'AbortError') {
          console.error('SSE Connection Error:', err);
          // Retry after 5 seconds if still subscribed
          setTimeout(() => {
            if (isSubscribed) connectToEvents();
          }, 5000);
        }
      }
    };
    
    connectToEvents();
    
    return () => {
      isSubscribed = false;
      controller.abort();
    };
  }, [activeChat?.id, activeChat?.current_doc_id, token]);

  const handleRegenerateSummary = async () => {
    if (!activeChat) return;
    try {
      // Set status to generating locally for immediate UI feedback
      setActiveChat(prev => ({ ...prev, summary_status: 'generating' }));
      setChats(prev => prev.map(c => c.id === activeChat.id ? { ...c, summary_status: 'generating' } : c));

      await apiClient.post(`/chats/${activeChat.id}/regenerate-summary`);
      toast?.success?.('Summary regeneration triggered.');
    } catch (err) {
      console.error('Error regenerating summary:', err);
      toast?.error?.(err.response?.data?.detail?.error?.message || 'Failed to regenerate summary');
      fetchChats();
    }
  };

  const getBubblePadding = (role) => {
    if (density === 'compact') {
      return role === 'user' ? '8px 12px' : '12px 16px';
    }
    return role === 'user' ? '12px 24px' : '24px 32px';
  };

  const getBubbleFontSize = () => {
    if (fontSize === 'small') return '13px';
    if (fontSize === 'large') return '17px';
    return '15px';
  };

  const fetchSettings = async () => {
    try {
      const res = await apiClient.get('/users/me/settings');
      if (res.data) {
        setFontSize(res.data.font_size || 'medium');
        setDensity(res.data.density || 'comfortable');
      }
    } catch (err) {
      console.error('Error fetching settings:', err);
    }
  };

  const fetchChats = async () => {
    try {
      const res = await apiClient.get('/chats');
      setChats(res.data);
    } catch (err) {
      console.error('Error fetching chats:', err);
    }
  };

  const fetchNotifications = async () => {
    try {
      const res = await apiClient.get('/notifications');
      setNotifications((res.data || []).filter(n => n.status !== 'read'));
    } catch (err) {
      console.error('Error fetching notifications:', err);
    }
  };

  const fetchWorkspaces = async () => {
    try {
      const res = await apiClient.get('/workspaces');
      setWorkspaces(res.data || []);
    } catch (err) {
      console.error('Error fetching workspaces:', err);
    }
  };

  const handleCreateWorkspace = async (e) => {
    e?.preventDefault();
    if (!workspaceName.trim()) return;
    setIsSubmittingWorkspace(true);
    try {
      const res = await apiClient.post('/workspaces', {
        name: workspaceName.trim(),
        chat_ids: selectedChatIds
      });
      const newWs = res.data;
      setWorkspaces(prev => [newWs, ...prev]);
      setShowCreateWorkspaceModal(false);
      setWorkspaceName('');
      setSelectedChatIds([]);
      toast?.success?.('Workspace created!');
      
      // Select newly created workspace chat
      if (newWs.workspace_chat) {
        selectChat(newWs.workspace_chat);
      }
    } catch (err) {
      console.error('Error creating workspace:', err);
      toast?.error?.(err.response?.data?.detail?.error?.message || 'Failed to create workspace');
    } finally {
      setIsSubmittingWorkspace(false);
    }
  };

  const handleUpdateWorkspace = async (e) => {
    e?.preventDefault();
    if (!workspaceName.trim() || !showEditWorkspaceModal) return;
    setIsSubmittingWorkspace(true);
    const wsId = showEditWorkspaceModal.id;
    const prevIds = new Set((showEditWorkspaceModal.member_chats || []).map(c => c.id));
    const nextIds = new Set(selectedChatIds);
    const toAdd = [...nextIds].filter(id => !prevIds.has(id));
    const toRemove = [...prevIds].filter(id => !nextIds.has(id));

    try {
      let latestRes = await apiClient.patch(`/workspaces/${wsId}`, {
        name: workspaceName.trim()
      });
      for (const chatId of toRemove) {
        latestRes = await apiClient.delete(`/workspaces/${wsId}/chats/${chatId}`);
      }
      for (const chatId of toAdd) {
        latestRes = await apiClient.post(`/workspaces/${wsId}/chats`, { chat_id: chatId });
      }
      setWorkspaces(prev => prev.map(w => w.id === wsId ? latestRes.data : w));
      setShowEditWorkspaceModal(null);
      setWorkspaceName('');
      setSelectedChatIds([]);
      toast?.success?.('Workspace updated!');
    } catch (err) {
      console.error('Error updating workspace:', err);
      toast?.error?.(err.response?.data?.detail?.error?.message || 'Failed to update workspace');
    } finally {
      setIsSubmittingWorkspace(false);
    }
  };

  const handleDeleteWorkspace = async (wsId) => {
    try {
      await apiClient.delete(`/workspaces/${wsId}`);
      setWorkspaces(prev => prev.filter(w => w.id !== wsId));
      toast?.success?.('Workspace deleted');
      fetchChats();
    } catch (err) {
      console.error('Error deleting workspace:', err);
      toast?.error?.('Failed to delete workspace');
    }
  };

  const selectChat = async (chat) => {
    setActiveChat(chat);
    if (window.innerWidth < 640) {
      setSidebarOpen(false);
    }
    setRenamingChatId(null);
    setMessages([]);
    setCitations([]);
    setStreamedResponse('');
    setCitationPanel(null);
    setDocViewerTab('document');
    if (!chat?.current_doc_id) {
      setDocViewerOpen(false);
    }

    if (chat.isOptimistic) return;

    try {
      const [messagesRes, chatMetaRes] = await Promise.allSettled([
        apiClient.get(`/chats/${chat.id}/messages`),
        apiClient.get(`/chats/${chat.id}`)
      ]);

      if (messagesRes.status === 'fulfilled') {
        setMessages(messagesRes.value.data);
        const allCitations = messagesRes.value.data
          .filter(m => m.role === 'assistant' && m.citations)
          .flatMap(m => m.citations);
        setCitations(allCitations);
      }

      if (chatMetaRes.status === 'fulfilled' && chatMetaRes.value?.data) {
        const fullChat = chatMetaRes.value.data;
        setActiveChat(prev => (prev?.id === chat.id ? { ...prev, ...fullChat } : prev));
        setChats(prev => prev.map(c => c.id === chat.id ? { ...c, ...fullChat } : c));
      }
    } catch (err) {
      console.error('Error fetching chat session details:', err);
    }
  };

  /**
   * Action 1: New Session — opens upload modal instead of blank chat
   */
  const handleCreateChat = () => {
    setShowNewSessionModal(true);
  };

  // Global shortcuts for sidebar (⌘K to search, ⌘N for new session)
  useEffect(() => {
    const handleGlobalShortcuts = (e) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault();
        sidebarSearchInputRef.current?.focus();
      }
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'n' && !e.shiftKey) {
        if (['INPUT', 'TEXTAREA'].includes(document.activeElement?.tagName)) return;
        e.preventDefault();
        handleCreateChat();
      }
    };
    window.addEventListener('keydown', handleGlobalShortcuts);
    return () => window.removeEventListener('keydown', handleGlobalShortcuts);
  }, []);

  const [deleteTargetChat, setDeleteTargetChat] = useState(null);

  const onRequestDeleteChat = (chat, e) => {
    e.stopPropagation();
    setDeleteTargetChat(chat);
  };

  /**
   * Action 2: Chat Deletion (Optimistic)
   */
  const confirmDeleteChat = async () => {
    if (!deleteTargetChat) return;
    const targetChat = deleteTargetChat;
    const targetId = targetChat.id;
    const previousChats = [...chats];
    const previousActiveChat = activeChat;

    setDeleteTargetChat(null);

    await optimisticUpdate({
      optimisticFn: () => {
        const remainingChats = chats.filter(c => c.id !== targetId);
        setChats(remainingChats);
        if (activeChat?.id === targetId) {
          const nextActive = remainingChats.length > 0 ? remainingChats[0] : null;
          setActiveChat(nextActive);
          if (nextActive) selectChat(nextActive);
          else setMessages([]);
        }
      },
      apiCall: async () => {
        await apiClient.delete(`/chats/${targetId}`);
      },
      rollbackFn: () => {
        setChats(previousChats);
        setActiveChat(previousActiveChat);
      },
      errorMessage: `⚠️ Couldn't delete session "${getChatTitle(targetChat)}". Restored.`,
      targetRef: sidebarSessionListRef,
      toast
    });
  };

  /**
   * Sidebar inline rename
   */
  const startSidebarRename = (chat, e) => {
    e.stopPropagation();
    setRenamingChatId(chat.id);
    setRenamingValue(getChatTitle(chat));
  };

  const handleSidebarRename = async (chat, e) => {
    e?.preventDefault();
    const newName = renamingValue.trim();
    if (!newName || newName.length > 60) { setRenamingChatId(null); return; }

    const previousChats = [...chats];
    const previousActiveChat = activeChat;

    await optimisticUpdate({
      optimisticFn: () => {
        const updatedChat = { ...chat, display_name: newName };
        setChats(chats.map(c => c.id === chat.id ? updatedChat : c));
        if (activeChat?.id === chat.id) setActiveChat(updatedChat);
        setRenamingChatId(null);
      },
      apiCall: async () => {
        const res = await apiClient.patch(`/chats/${chat.id}`, { display_name: newName });
        setChats(prev => prev.map(c => c.id === chat.id ? res.data : c));
        if (activeChat?.id === chat.id) setActiveChat(res.data);
      },
      rollbackFn: () => {
        setChats(previousChats);
        setActiveChat(previousActiveChat);
      },
      errorMessage: `⚠️ Couldn't rename session. Restored.`,
      targetRef: sidebarSessionListRef,
      toast
    });
  };

  /**
   * Action 3: Notification Dismissal (Optimistic)
   */
  const handleDismissNotification = async (notifId, e) => {
    if (e) e.stopPropagation();
    const previousNotifications = [...notifications];

    await optimisticUpdate({
      optimisticFn: () => {
        setNotifications(notifications.filter(n => n.id !== notifId));
      },
      apiCall: async () => {
        await apiClient.patch(`/notifications/${notifId}`, { status: 'read' });
      },
      rollbackFn: () => {
        setNotifications(previousNotifications);
      },
      errorMessage: "⚠️ Couldn't dismiss notification. Restored.",
      targetRef: alertsDropdownRef,
      toast
    });
  };

  const processFileUpload = async (file) => {
    if (!file) return;

    setIsUploading(true);
    clearUploadStatus();

    let targetChat;

    // Auto-create a chat session if none exists or none is selected
    if (!activeChat) {
      try {
        const createRes = await apiClient.post('/chats', { title: file.name || 'New Chat' });
        const newChat = createRes.data;
        setChats(prev => [newChat, ...prev]);
        setActiveChat(newChat);
        targetChat = newChat;
      } catch (chatErr) {
        console.error('Failed to auto-create chat session:', chatErr);
        showUploadError(chatErr.response?.data?.detail?.error?.message || 'Could not create a chat session for upload.');
        setIsUploading(false);
        return;
      }
    } else {
      targetChat = activeChat;
    }

    const formData = new FormData();
    formData.append('file', file);
    formData.append('chat_id', targetChat.id);

    try {
      const res = await apiClient.post('/documents/upload', formData, {
        headers: {
          'Content-Type': 'multipart/form-data'
        }
      });
      
      showUploadSuccess(`Uploaded: ${res.data.filename} (indexing…)`);

      // 1. Immediately activate document workspace with document info from upload response
      const updatedChat = {
        ...targetChat,
        current_doc_id: res.data.id,
        display_name: res.data.filename || targetChat.display_name,
        title: targetChat.title === 'New Chat' ? res.data.filename : targetChat.title,
        summary_status: 'generating',
        indexing_status: res.data.indexing_status || 'indexing',
      };
      setChats(prevChats => prevChats.map(c => c.id === targetChat.id ? updatedChat : c));
      setActiveChat(updatedChat);

      // 2. Non-blocking secondary sync for background notifications & server meta
      try {
        const updatedChatRes = await apiClient.get(`/chats/${targetChat.id}`);
        if (updatedChatRes.data) {
          const syncedChat = {
            ...updatedChatRes.data,
            current_doc_id: updatedChatRes.data.current_doc_id || res.data.id,
            display_name: updatedChatRes.data.display_name || res.data.filename || updatedChatRes.data.title
          };
          setChats(prevChats => prevChats.map(c => c.id === targetChat.id ? syncedChat : c));
          setActiveChat(prev => (prev?.id === targetChat.id ? { ...prev, ...syncedChat } : prev));
        }
        fetchNotifications();
      } catch (syncErr) {
        console.warn('Non-fatal: could not sync latest chat metadata after upload:', syncErr);
      }
    } catch (err) {
      console.error('Upload failed:', err);
      const detail = err.response?.data?.detail;
      showUploadError(typeof detail === 'string' ? detail : detail?.error?.message || 'File validation or indexing failed.');
    } finally {
      setIsUploading(false);
      if (fileInputRef.current) {
        fileInputRef.current.value = '';
      }
    }
  };

  const handleFileUpload = (e) => {
    const file = e.target.files?.[0];
    if (file) {
      processFileUpload(file);
    }
  };

  // New session flow: always creates a fresh chat then uploads
  const handleNewSessionUpload = async (file) => {
    if (!file) return;
    setIsUploading(true);
    clearUploadStatus();

    let newChat;
    try {
      const createRes = await apiClient.post('/chats', { title: file.name || 'New Session' });
      newChat = createRes.data;
      setChats(prev => [newChat, ...prev]);
      setActiveChat(newChat);
    } catch (chatErr) {
      showUploadError(chatErr.response?.data?.detail?.error?.message || 'Could not create session.');
      setIsUploading(false);
      return;
    }

    const formData = new FormData();
    formData.append('file', file);
    formData.append('chat_id', newChat.id);

    try {
      const res = await apiClient.post('/documents/upload', formData, {
        headers: { 'Content-Type': 'multipart/form-data' }
      });

      showUploadSuccess(`Uploaded: ${res.data.filename} (indexing…)`);
      setShowNewSessionModal(false);

      // 1. Immediately activate document workspace with document info from upload response
      const updatedChat = {
        ...newChat,
        current_doc_id: res.data.id,
        display_name: res.data.filename || newChat.display_name,
        title: newChat.title === 'New Session' ? res.data.filename : newChat.title,
        summary_status: 'generating',
        indexing_status: res.data.indexing_status || 'indexing',
      };
      setChats(prev => prev.map(c => c.id === newChat.id ? updatedChat : c));
      setActiveChat(updatedChat);

      // 2. Non-blocking secondary sync
      try {
        const updatedChatRes = await apiClient.get(`/chats/${newChat.id}`);
        if (updatedChatRes.data) {
          const syncedChat = {
            ...updatedChatRes.data,
            current_doc_id: updatedChatRes.data.current_doc_id || res.data.id,
            display_name: updatedChatRes.data.display_name || res.data.filename || updatedChatRes.data.title
          };
          setChats(prev => prev.map(c => c.id === newChat.id ? syncedChat : c));
          setActiveChat(prev => (prev?.id === newChat.id ? { ...prev, ...syncedChat } : prev));
        }
        fetchNotifications();
      } catch (syncErr) {
        console.warn('Non-fatal: could not sync latest chat metadata after upload:', syncErr);
      }
    } catch (err) {
      const detail = err.response?.data?.detail;
      showUploadError(typeof detail === 'string' ? detail : detail?.error?.message || 'Indexing failed.');
    } finally {
      setIsUploading(false);
      if (newSessionFileInputRef.current) newSessionFileInputRef.current.value = '';
    }
  };

  const handleHeroDragOver = (e) => {
    e.preventDefault();
    e.stopPropagation();
    setIsHeroDragging(true);
  };

  const handleHeroDragLeave = (e) => {
    e.preventDefault();
    e.stopPropagation();
    setIsHeroDragging(false);
  };

  const handleHeroDrop = (e) => {
    e.preventDefault();
    e.stopPropagation();
    setIsHeroDragging(false);
    const file = e.dataTransfer.files?.[0];
    if (file) {
      processFileUpload(file);
    }
  };

  const handleLoadSample = async (sample) => {
    if (isUploading) return;
    try {
      const file = new File([sample.content], sample.filename, { type: 'text/plain' });
      await processFileUpload(file);
      setQueryText(sample.question);
      setTimeout(() => {
        if (textareaRef.current) {
          textareaRef.current.focus();
          textareaRef.current.style.height = 'auto';
          textareaRef.current.style.height = Math.min(textareaRef.current.scrollHeight, 160) + 'px';
        }
      }, 150);
    } catch (err) {
      console.error('Failed to load sample document:', err);
      toast?.error?.('Could not load sample document');
    }
  };

  const handleUseSamplePrompt = async (question) => {
    if (!activeChat) {
      try {
        const createRes = await apiClient.post('/chats', { title: 'Research Session' });
        const newChat = createRes.data;
        setChats(prev => [newChat, ...prev]);
        setActiveChat(newChat);
      } catch (err) {
        console.error('Failed to create session:', err);
      }
    }
    setQueryText(question);
    setTimeout(() => {
      if (textareaRef.current) {
        textareaRef.current.focus();
        textareaRef.current.style.height = 'auto';
        textareaRef.current.style.height = Math.min(textareaRef.current.scrollHeight, 160) + 'px';
      }
    }, 50);
  };

  const handleDragOver = (e) => {
    e.preventDefault();
    e.stopPropagation();
  };

  const handleDrop = (e) => {
    e.preventDefault();
    e.stopPropagation();
    const file = e.dataTransfer.files?.[0];
    if (file) {
      processFileUpload(file);
    }
  };

  const handleSendQuery = async (e) => {
    e?.preventDefault();
    if (!queryText.trim() || isGenerating) return;

    let targetChat = activeChat;
    if (!targetChat) {
      try {
        const createRes = await apiClient.post('/chats', { title: queryText.trim().slice(0, 32) || 'New Session' });
        targetChat = createRes.data;
        setChats(prev => [targetChat, ...prev]);
        setActiveChat(targetChat);
      } catch (chatErr) {
        console.error('Failed to auto-create session for query:', chatErr);
        toast?.error?.('Could not initialize session.');
        return;
      }
    }

    // Block queries while document is still indexing
    if (targetChat.current_doc_id && targetChat.indexing_status === 'indexing') {
      toast?.error?.('Document is still indexing. Please wait a moment and try again.');
      return;
    }

    const userMessageText = queryText;
    setQueryText('');
    if (textareaRef.current) {
      textareaRef.current.style.height = 'auto';
    }
    setMessages(prev => [...prev, { role: 'user', content: userMessageText, created_at: new Date() }]);
    setIsGenerating(true);
    setStreamedResponse('');

    try {
      const response = await fetch(`/api/chats/${targetChat.id}/messages`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'Authorization': `Bearer ${token}`
        },
        body: JSON.stringify({
          content: userMessageText,
          provider: provider,
          web_search: webSearchEnabled
        })
      });

      if (!response.ok) {
        const errorData = await response.json();
        throw new Error(errorData.detail?.error?.message || 'Failed to submit query');
      }

      const reader = response.body.getReader();
      const decoder = new TextDecoder('utf-8');
      let done = false;
      let buffer = '';
      let tempAnswer = '';
      let pendingWebSources = [];
      let systemWarningText = null;

      while (!done) {
        const { value, done: readerDone } = await reader.read();
        done = readerDone;
        buffer += decoder.decode(value || new Uint8Array(), { stream: !done });

        // SSE framing parser with cross-chunk line buffering
        const lines = buffer.split('\n');
        buffer = done ? '' : (lines.pop() || '');
        for (const rawLine of lines) {
          const line = rawLine.trim();
          if (line.startsWith('data: ')) {
            try {
              const data = JSON.parse(line.substring(6));
              if (data.type === 'token') {
                tempAnswer += data.content;
                setStreamedResponse(tempAnswer);
              } else if (data.type === 'query_plan') {
                setActiveQueryPlan(data.plan || null);
              } else if (data.type === 'web_search_status') {
                setWebSearchCount(data.count || 0);
                if (data.warning) systemWarningText = data.warning;
              } else if (data.type === 'sources') {
                pendingWebSources = data.sources || [];
              } else if (data.type === 'warning') {
                systemWarningText = data.message;
              } else if (data.type === 'done') {
                const finalWebSources = (data.web_sources && data.web_sources.length > 0)
                  ? data.web_sources
                  : pendingWebSources;
                const finalWarning = data.system_warning || systemWarningText;

                // Final answer arrived
                const finalAssistantMessage = {
                  id: data.message_id,
                  role: 'assistant',
                  content: data.full_response || tempAnswer,
                  citations: data.citations || [],
                  created_at: new Date(),
                  web_sources: finalWebSources,
                  system_warning: finalWarning,
                  retrieval: data.retrieval || null,
                  cache: data.cache || null,
                  query_plan: data.query_plan || null
                };

                setMessages(prev => [...prev, finalAssistantMessage]);

                if (data.retrieval && data.message_id) {
                  setRetrievalMetaMap(prev => ({ ...prev, [data.message_id]: data.retrieval }));
                }
                if (data.cache?.hit && data.message_id) {
                  setCacheMetaMap(prev => ({ ...prev, [data.message_id]: data.cache }));
                }
                if (data.query_plan && data.message_id) {
                  setQueryPlanMap(prev => ({ ...prev, [data.message_id]: data.query_plan }));
                }
                setActiveQueryPlan(null);

                if (finalWebSources && finalWebSources.length > 0) {
                  setWebSourcesMap(prev => {
                    const newMap = { ...prev };
                    const msgId = data.message_id || `msg_${Date.now()}`;
                    newMap[msgId] = finalWebSources;
                    if (data.full_response) {
                      newMap[data.full_response.slice(0, 40)] = finalWebSources;
                    }
                    return newMap;
                  });
                }

                setStreamedResponse('');
                setIsGenerating(false);
                setWebSearchCount(0);

                // Background sync with database
                try {
                  const res = await apiClient.get(`/chats/${targetChat.id}/messages`);
                  if (res.data && res.data.length > 0) {
                    setMessages(res.data);
                    const allCitations = res.data
                      .filter(m => m.role === 'assistant' && m.citations)
                      .flatMap(m => m.citations);
                    setCitations(allCitations);
                  }
                } catch (syncErr) {
                  console.error('Background sync failed:', syncErr);
                }
              } else if (data.type === 'error') {
                setIsGenerating(false);
                setStreamedResponse('');
                setMessages(prev => [
                  ...prev,
                  {
                    role: 'assistant',
                    content: `⚠️ ${data.message || 'Failed to generate response, please try again.'}`,
                    is_error: true,
                    created_at: new Date()
                  }
                ]);
                return;
              }
            } catch (e) {
              // Ignore incomplete lines
            }
          }
        }
      }

      setIsGenerating(false);
      setStreamedResponse('');
    } catch (err) {
      setIsGenerating(false);
      setStreamedResponse('');
      const isNetworkError = err instanceof TypeError || err.message?.includes('fetch') || !err.message;
      setMessages(prev => [
        ...prev,
        {
          role: 'assistant',
          content: isNetworkError
            ? '⚠️ Connection failed — unable to reach the AI service. Please check your connection and try again.'
            : `⚠️ ${err.message || 'Failed to generate response, please try again.'}`,
          is_error: true,
          created_at: new Date()
        }
      ]);
    }
  };

  const activeDocType = activeChat ? getChatDocType(activeChat) : null;

  const sidebarContent = (
    <>
      <div className="rail-actions">
        <button
          ref={newChatBtnRef}
          type="button"
          className="rail-new-btn"
          onClick={handleCreateChat}
          title="New session (⌘N)"
        >
          <span className="rail-new-btn-label">
            <Plus className="icon-small" />
            {sidebarOpen && <span>New session</span>}
          </span>
          {sidebarOpen && <kbd className="rail-kbd">⌘N</kbd>}
        </button>
        <button
          type="button"
          className="rail-ws-btn"
          onClick={() => {
            setWorkspaceName('');
            setSelectedChatIds([]);
            setShowCreateWorkspaceModal(true);
          }}
          title="Create workspace"
          aria-label="Create workspace"
        >
          <FolderPlus className="icon-small" />
        </button>
      </div>

      {sidebarOpen && (
        <div className="rail-search">
          <Search className="rail-search-icon" />
          <input
            ref={sidebarSearchInputRef}
              type="text"
              className="rail-search-input"
              placeholder="Search sessions..."
              value={sidebarSearchQuery}
              onChange={(e) => setSidebarSearchQuery(e.target.value)}
            />
            {sidebarSearchQuery ? (
              <button
                type="button"
                className="rail-search-clear"
                onClick={() => setSidebarSearchQuery('')}
                title="Clear search"
              >
                <X className="icon-tiny" />
              </button>
            ) : (
              <kbd className="rail-kbd">⌘K</kbd>
            )}
          </div>
        )}

        {sidebarOpen && <SidebarNudgeBanner />}

        {sidebarOpen && (
          <div ref={sidebarSessionListRef} className="rail-scroll">
            <div>
              {(() => {
                const nonWorkspaceChats = chats.filter(c => !c.is_workspace_chat);
                const displayedChats = sidebarSearchQuery.trim()
                  ? nonWorkspaceChats.filter(c => {
                      const title = getChatTitle(c).toLowerCase();
                      const doc = (c.doc_filename || c.document_name || c.display_name || '').toLowerCase();
                      const q = sidebarSearchQuery.toLowerCase();
                      return title.includes(q) || doc.includes(q);
                    })
                  : nonWorkspaceChats;

                if (displayedChats.length === 0) {
                  return (
                    <div className="rail-empty">
                      {sidebarSearchQuery.trim()
                        ? `No sessions matching "${sidebarSearchQuery}"`
                        : 'No sessions yet. Start one with New session.'}
                    </div>
                  );
                }

                return groupChatsByPeriod(displayedChats).map(group => (
                  <div key={group.title} className="rail-group">
                    <div className="rail-group-title">{group.title}</div>
                    {group.items.map(chat => {
                      const docType = getChatDocType(chat);
                      return (
                        <div
                          key={chat.id}
                          className={`rail-session-row ${activeChat?.id === chat.id ? 'active' : ''} ${chat.isOptimistic ? 'is-optimistic' : ''}`}
                          onClick={() => renamingChatId !== chat.id && selectChat(chat)}
                        >
                          {renamingChatId === chat.id ? (
                            <form
                              onSubmit={(e) => handleSidebarRename(chat, e)}
                              style={{ flex: 1, display: 'flex', gap: '4px', alignItems: 'center' }}
                              onClick={e => e.stopPropagation()}
                            >
                              <input
                                autoFocus
                                className="rail-search-input"
                                value={renamingValue}
                                onChange={e => setRenamingValue(e.target.value)}
                                maxLength={60}
                                style={{ height: '24px', padding: '0 6px' }}
                                onBlur={() => setRenamingChatId(null)}
                                onKeyDown={e => e.key === 'Escape' && setRenamingChatId(null)}
                              />
                              <button type="submit" className="rail-row-btn" style={{ color: 'var(--status-success)' }} title="Save">✓</button>
                            </form>
                          ) : (
                            <>
                              {docType ? (
                                <FileText className="rail-session-icon" />
                              ) : (
                                <MessageSquare className="rail-session-icon" />
                              )}
                              <span className="rail-session-title">{getChatTitle(chat)}</span>
                              {docType && !chat.isOptimistic && (
                                <span className="rail-session-doc-tag">{docType}</span>
                              )}
                              {chat.indexing_status === 'indexing' && (
                                <span className="rail-session-doc-tag indexing">indexing</span>
                              )}
                              {chat.indexing_status === 'failed' && (
                                <span className="rail-session-doc-tag failed">index failed</span>
                              )}
                              {chat.isOptimistic ? (
                                <span className="rail-session-doc-tag">...</span>
                              ) : (
                                <div className="rail-row-actions">
                                  <button
                                    type="button"
                                    className="rail-row-btn"
                                    onClick={(e) => startSidebarRename(chat, e)}
                                    title="Rename"
                                  >
                                    <Pencil className="icon-tiny" />
                                  </button>
                                  <button
                                    type="button"
                                    className="rail-row-btn danger"
                                    onClick={(e) => onRequestDeleteChat(chat, e)}
                                    title="Delete"
                                  >
                                    <Trash2 className="icon-tiny" />
                                  </button>
                                </div>
                              )}
                            </>
                          )}
                        </div>
                      );
                    })}
                  </div>
                ));
              })()}
            </div>

            <div className="rail-workspaces">
              <div className="rail-section-label">
                <span>Workspaces ({workspaces.length})</span>
                <button
                  type="button"
                  className="rail-row-btn"
                  onClick={() => {
                    setWorkspaceName('');
                    setSelectedChatIds([]);
                    setShowCreateWorkspaceModal(true);
                  }}
                  title="Create workspace"
                >
                  <Plus className="icon-tiny" />
                </button>
              </div>

              {workspaces.length === 0 ? (
                <button
                  type="button"
                  className="rail-ws-empty"
                  onClick={() => {
                    setWorkspaceName('');
                    setSelectedChatIds([]);
                    setShowCreateWorkspaceModal(true);
                  }}
                >
                  <FolderPlus className="icon-small" />
                  <span>Combine up to 4 documents</span>
                </button>
              ) : (
                workspaces.map(ws => {
                  const isCollapsed = collapsedWorkspaces.has(ws.id);
                  const toggleCollapse = () => {
                    setCollapsedWorkspaces(prev => {
                      const next = new Set(prev);
                      if (next.has(ws.id)) next.delete(ws.id);
                      else next.add(ws.id);
                      return next;
                    });
                  };

                  return (
                    <div key={ws.id} className="rail-ws-group">
                      <div className="rail-ws-header" onClick={toggleCollapse}>
                        <div className="rail-ws-header-left">
                          <Folder className="rail-session-icon" />
                          <span className="rail-session-title">{ws.name}</span>
                          <span className="rail-ws-count">{ws.member_chats?.length || 0}/4</span>
                        </div>
                        <div style={{ display: 'flex', alignItems: 'center', gap: 2 }} onClick={e => e.stopPropagation()}>
                          <button
                            type="button"
                            className="rail-row-btn"
                            onClick={() => {
                              setShowEditWorkspaceModal(ws);
                              setWorkspaceName(ws.name);
                              setSelectedChatIds(ws.member_chats?.map(c => c.id) || []);
                            }}
                            title="Edit workspace"
                          >
                            <Pencil className="icon-tiny" />
                          </button>
                          <button
                            type="button"
                            className="rail-row-btn danger"
                            onClick={() => handleDeleteWorkspace(ws.id)}
                            title="Delete workspace"
                          >
                            <Trash2 className="icon-tiny" />
                          </button>
                          <button type="button" className="rail-row-btn" onClick={toggleCollapse}>
                            {isCollapsed ? <ChevronRight className="icon-tiny" /> : <ChevronDown className="icon-tiny" />}
                          </button>
                        </div>
                      </div>

                      {!isCollapsed && (
                        <div className="rail-ws-children">
                          {ws.workspace_chat && (
                            <div
                              className={`rail-session-row ${activeChat?.id === ws.workspace_chat.id ? 'active' : ''}`}
                              onClick={() => selectChat(ws.workspace_chat)}
                            >
                              <Sparkles className="rail-session-icon" style={{ color: 'var(--accent)' }} />
                              <span className="rail-session-title">{getChatTitle(ws.workspace_chat)}</span>
                            </div>
                          )}
                          {ws.member_chats?.map(mChat => (
                            <div
                              key={mChat.id}
                              className={`rail-session-row ${activeChat?.id === mChat.id ? 'active' : ''}`}
                              onClick={() => selectChat(mChat)}
                            >
                              <FileText className="rail-session-icon" />
                              <span className="rail-session-title">{getChatTitle(mChat)}</span>
                            </div>
                          ))}
                        </div>
                      )}
                    </div>
                  );
                })
              )}
            </div>
          </div>
        )}
    </>
  );

  const uploadBanners = (
    <>
      <input 
        type="file" 
        ref={fileInputRef} 
        style={{ display: 'none' }} 
        onChange={handleFileUpload}
        accept=".pdf,.docx,.doc,.xlsx,.xls,.pptx,.ppt,.md,.html,.htm,.txt"
      />

      {isUploading && (
        <div className="status-banner info">
          <div className="status-banner-left">
            <div className="spinner"></div>
            <span>Indexing document — building vector embeddings...</span>
          </div>
        </div>
      )}

      {uploadError && (
        <div className="status-banner error">
          <div className="status-banner-left">
            <AlertTriangle className="icon-small" />
            <span>Upload failed: {uploadError}</span>
          </div>
          <button type="button" className="status-banner-dismiss" onClick={() => setUploadError('')} aria-label="Dismiss upload error">
            <X className="icon-small" />
          </button>
        </div>
      )}

      {uploadSuccess && (
        <div className="status-banner success">
          <div className="status-banner-left">
            <CheckCircle className="icon-small" />
            <span>Document indexed: {uploadSuccess}</span>
          </div>
          <button type="button" className="status-banner-dismiss" onClick={() => setUploadSuccess('')} aria-label="Dismiss upload success">
            <X className="icon-small" />
          </button>
        </div>
      )}
    </>
  );

  const citationDrawer = (
    <DocumentViewerPanel
      open={docViewerOpen}
      activeTab={docViewerTab}
      onTabChange={setDocViewerTab}
      onClose={() => setDocViewerOpen(false)}
      docId={activeChat?.current_doc_id || null}
      activeChat={activeChat}
      citation={citationPanel}
      onRegenerateSummary={handleRegenerateSummary}
    />
  );

  return (
    <>
      <AppShell
        title={activeChat ? getChatTitle(activeChat) : 'Research'}
        titleBadge={
          activeDocType ? (
            <span className="workspace-topbar-doc-pill">
              <FileText className="icon-tiny" />
              {activeDocType}
            </span>
          ) : null
        }
        headerRight={
          <>
            {activeChat?.current_doc_id && (
              <button
                type="button"
                className={`topbar-doc-toggle ${docViewerOpen ? 'active' : ''}`}
                onClick={toggleDocViewer}
                title={docViewerOpen ? 'Hide document viewer' : 'Open document viewer'}
                aria-pressed={docViewerOpen}
              >
                <BookOpen className="icon-small" />
                <span>Document</span>
              </button>
            )}
            <ModelSelector currentModelValue={provider} onChange={setProvider} />
            <AlertsDropdown notifications={notifications} onDismiss={handleDismissNotification} />
          </>
        }
        sidebarContent={sidebarContent}
        sidebarOpen={sidebarOpen}
        onToggleSidebar={() => setSidebarOpen(!sidebarOpen)}
        onBrandClick={() => setActiveChat(null)}
        banners={uploadBanners}
        rightPanel={citationDrawer}
        scrollable={false}
      >

        {/* 1. Empty State: Centered Research Hub */}
          {!activeChat?.current_doc_id && messages.length === 0 && !streamedResponse ? (
            <div className="central-research-hub">
              <div className="central-hub-brand">
                <div className="central-hub-logo">
                  <LexisLogo size={48} />
                </div>
                <h1 className="central-hub-title">Where would you like to begin?</h1>
                <p className="central-hub-subtitle">
                  Ask complex research questions, analyze documentation, or verify claims across primary sources.
                </p>
              </div>

              {/* Unified Central Research Card */}
              <form 
                onSubmit={handleSendQuery} 
                className={`central-prompt-card ${isHeroDragging ? 'drag-over' : ''}`}
                onDragOver={handleHeroDragOver}
                onDragLeave={handleHeroDragLeave}
                onDrop={handleHeroDrop}
              >
                {isHeroDragging ? (
                  <div className="central-drag-overlay">
                    <Upload className="icon-large" />
                    <span>Drop document here to attach & index</span>
                  </div>
                ) : (
                  <>
                    <textarea 
                      ref={textareaRef}
                      className="central-textarea"
                      placeholder="Ask a research question, test a prompt, or drop a document to index..."
                      value={queryText}
                      onChange={(e) => {
                        setQueryText(e.target.value);
                        e.target.style.height = 'auto';
                        e.target.style.height = Math.min(e.target.scrollHeight, 180) + 'px';
                      }}
                      disabled={isGenerating || isUploading}
                      rows={2}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter' && !e.shiftKey) {
                          e.preventDefault();
                          handleSendQuery();
                        }
                      }}
                      autoFocus
                    />

                    <div className="central-prompt-toolbar">
                      <div className="central-toolbar-left">
                        <button
                          type="button"
                          className="central-action-btn"
                          onClick={() => fileInputRef.current?.click()}
                          disabled={isUploading}
                          title="Attach document (PDF, DOCX, TXT)"
                        >
                          <Paperclip className="icon-small" />
                          <span>Attach Document</span>
                        </button>

                        <button
                          id="web-search-toggle"
                          type="button"
                          className={`central-action-btn ${webSearchEnabled ? 'active' : ''}`}
                          onClick={() => setWebSearchEnabled(!webSearchEnabled)}
                          title="Enable web search to augment document retrieval with live web sources"
                        >
                          <Globe className="icon-small" />
                          <span>Web Search</span>
                          {webSearchEnabled && <span className="central-live-dot" />}
                        </button>
                      </div>

                      <div className="central-toolbar-right">
                        <span className="central-shortcut-hint">⌘ ↵ Send</span>
                        <button 
                          type="submit" 
                          className="central-submit-btn"
                          disabled={!queryText.trim() || isGenerating || isUploading}
                          title="Send query"
                        >
                          {isGenerating ? <div className="spinner-tiny" /> : <ArrowRight className="icon-small" />}
                        </button>
                      </div>
                    </div>
                  </>
                )}
              </form>

              {/* Minimal Query Starter Chips Directly Below Input */}
              <div className="central-starters-wrapper">
                <div className="central-starters-grid">
                  {SAMPLE_CORPORA.map((sample) => (
                    <div 
                      key={sample.id} 
                      className="central-starter-card"
                      onClick={() => handleUseSamplePrompt(sample.question)}
                    >
                      <div className="starter-card-header">
                        <span className="starter-card-tag">{sample.category}</span>
                        <button
                          type="button"
                          className="starter-load-btn"
                          onClick={(e) => {
                            e.stopPropagation();
                            handleLoadSample(sample);
                          }}
                          disabled={isUploading}
                          title="Load sample document into vector index"
                        >
                          <Sparkles className="icon-tiny" />
                          <span>Index Sample</span>
                        </button>
                      </div>
                      <p className="starter-card-prompt">
                        "{sample.question}"
                      </p>
                    </div>
                  ))}
                </div>
              </div>
            </div>
          ) : (
            /* 2. Active State: Chat Feed + Docked Input Bar at Bottom */
            <>
              <div className="chat-feed" aria-busy={isGenerating}>
                {activeChat?.current_doc_id && (
                  <DocumentOverview 
                    activeChat={activeChat} 
                    onRegenerate={handleRegenerateSummary}
                  />
                )}

                {messages.map((m, idx) => (
                  <motion.div 
                    key={idx} 
                    className={`message-bubble ${m.role === 'user' ? 'message-bubble-user' : m.is_error ? 'message-bubble-error' : 'message-bubble-assistant'}`}
                    initial={{ opacity: 0, y: 8 }}
                    animate={{ opacity: 1, y: 0 }}
                    transition={{ duration: 0.3, ease: [0.16, 1, 0.3, 1] }}
                    style={{
                      padding: getBubblePadding(m.role),
                      fontSize: getBubbleFontSize(),
                      lineHeight: fontSize === 'small' ? '1.4' : fontSize === 'large' ? '1.8' : '1.6'
                    }}
                  >
                    {m.system_warning && (
                      <div className="system-warning-pill">
                        <AlertTriangle className="icon-small" />
                        <span>{m.system_warning}</span>
                      </div>
                    )}
                    {m.role === 'user' || m.is_error ? (
                      <div style={{ marginBottom: '6px', whiteSpace: 'pre-wrap' }}>{m.content}</div>
                    ) : (
                      <FormattedMessage 
                        content={m.content} 
                        citations={m.citations} 
                        onCitationClick={openCitationViewer} 
                      />
                    )}

                    {/* Retrieval, semantic cache, & query plan badges (v1.2 + v1.3 + v1.4) */}
                    {(() => {
                      const rMeta = m.role === 'assistant' && !m.is_error
                        ? (m.retrieval || (m.id && retrievalMetaMap[m.id]))
                        : null;
                      const cMeta = m.role === 'assistant' && !m.is_error
                        ? (m.cache?.hit ? m.cache : (m.id && cacheMetaMap[m.id]))
                        : null;
                      const qPlan = m.role === 'assistant' && !m.is_error
                        ? (m.query_plan || (m.id && queryPlanMap[m.id]))
                        : null;
                      const planKey = m.id || `idx_${idx}`;
                      const isPlanExpanded = expandedPlanIds.has(planKey);
                      const hasMultiStepPlan = qPlan && Array.isArray(qPlan.steps) && qPlan.steps.length > 1;
                      if (!rMeta && !cMeta && !hasMultiStepPlan) return null;
                      const modeLabel = rMeta
                        ? (rMeta.mode === 'hybrid'
                            ? 'Hybrid'
                            : rMeta.mode === 'bm25'
                              ? 'BM25'
                              : 'Dense')
                        : null;
                      return (
                        <div className="msg-meta-row">
                          <div className="msg-meta-chips">
                            {rMeta && (
                              <div
                                className="msg-chip"
                                title={`Dense: ${rMeta.dense_count ?? 0} · BM25: ${rMeta.bm25_count ?? 0}${rMeta.reranked ? ' · Cross-Encoder Reranked' : ''}${rMeta.dense_skipped_reason ? ` · Fallback (${rMeta.dense_skipped_reason})` : ''}`}
                              >
                                <span>{modeLabel}</span>
                                {rMeta.reranked && <span>· Reranked</span>}
                              </div>
                            )}
                            {cMeta?.hit && (
                              <div
                                className="msg-chip cache"
                                title={`Semantic cache ${cMeta.match_type} hit · Similarity: ${Math.round((cMeta.similarity ?? 1) * 100)}% · Lookup: ${cMeta.latency_ms ?? 0}ms`}
                              >
                                <span>
                                  Cached · {cMeta.match_type === 'exact'
                                    ? 'Exact'
                                    : `${Math.round((cMeta.similarity ?? 0) * 100)}%`}
                                </span>
                              </div>
                            )}
                            {hasMultiStepPlan && (
                              <button
                                type="button"
                                className="msg-chip plan"
                                onClick={() => setExpandedPlanIds(prev => {
                                  const next = new Set(prev);
                                  if (next.has(planKey)) next.delete(planKey);
                                  else next.add(planKey);
                                  return next;
                                })}
                                title={qPlan.reasoning || 'View multi-step query plan'}
                              >
                                <span>Plan · {qPlan.steps.length} steps ({qPlan.strategy})</span>
                              </button>
                            )}
                          </div>
                          {hasMultiStepPlan && isPlanExpanded && (
                            <div className="msg-plan-drawer">
                              <div style={{ color: 'var(--text-tertiary)', fontFamily: 'var(--font-mono)', fontSize: '10px' }}>
                                {qPlan.reasoning} · planner: {qPlan.planner}
                              </div>
                              {qPlan.steps.map((step) => (
                                <div key={step.id} style={{ display: 'flex', alignItems: 'baseline', gap: '8px' }}>
                                  <span style={{ color: 'var(--accent)', fontFamily: 'var(--font-mono)', fontSize: '10px' }}>
                                    #{step.id}
                                  </span>
                                  <span style={{ flex: 1 }}>
                                    <strong>{step.purpose}:</strong> {step.query}
                                  </span>
                                  <span style={{ fontSize: '10px', fontFamily: 'var(--font-mono)', color: 'var(--text-tertiary)', textTransform: 'uppercase' }}>
                                    {step.source}
                                  </span>
                                </div>
                              ))}
                            </div>
                          )}
                        </div>
                      );
                    })()}

                    {/* Web Sources Grid Display */}
                    {(() => {
                      const sources = m.web_sources || (m.message_id && webSourcesMap[m.message_id]) || webSourcesMap[idx];
                      if (!sources || sources.length === 0) return null;
                      return (
                        <div className="web-sources-section">
                          <div className="web-sources-header">
                            <Globe className="icon-small" />
                            <span>Web Sources</span>
                          </div>
                          <div className="web-sources-grid">
                            {sources.map((ws, wsIdx) => (
                              <a 
                                key={wsIdx} 
                                href={ws.url} 
                                target="_blank" 
                                rel="noopener noreferrer" 
                                className="web-source-card"
                                onClick={(e) => e.stopPropagation()}
                              >
                                <div className="ws-card-title">
                                  <span>{ws.title}</span>
                                  <ExternalLink className="icon-tiny" />
                                </div>
                                <div className="ws-card-snippet">{ws.snippet}</div>
                                <div className="ws-card-url">{(() => {
                                  try {
                                    return new URL(ws.url).hostname;
                                  } catch {
                                    return ws.url || 'web';
                                  }
                                })()}</div>
                              </a>
                            ))}
                          </div>
                        </div>
                      );
                    })()}
                  </motion.div>
                ))}

                {streamedResponse && (
                  <motion.div 
                    initial={{ opacity: 0, y: 8 }}
                    animate={{ opacity: 1, y: 0 }}
                    transition={{ duration: 0.3 }}
                    className="message-bubble message-bubble-assistant"
                    style={{
                      padding: getBubblePadding('assistant'),
                      fontSize: getBubbleFontSize(),
                      lineHeight: fontSize === 'small' ? '1.4' : fontSize === 'large' ? '1.8' : '1.6'
                    }}
                  >
                    <FormattedMessage 
                      content={streamedResponse} 
                      citations={citations} 
                      onCitationClick={openCitationViewer} 
                    />
                    <span className="streaming-cursor">█</span>
                  </motion.div>
                )}

                {isGenerating && !streamedResponse && (
                  <motion.div 
                    initial={{ opacity: 0, y: 8 }}
                    animate={{ opacity: 1, y: 0 }}
                    transition={{ duration: 0.3 }}
                    className="message-bubble message-bubble-assistant"
                    style={{
                      padding: getBubblePadding('assistant'),
                      fontSize: getBubbleFontSize(),
                      lineHeight: fontSize === 'small' ? '1.4' : fontSize === 'large' ? '1.8' : '1.6'
                    }}
                  >
                    <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
                      <div className="thinking-indicator">
                        <div className="thinking-dot"></div>
                        <div className="thinking-dot"></div>
                        <div className="thinking-dot"></div>
                      </div>
                      <span className="thinking-label">
                        {activeQueryPlan && activeQueryPlan.steps?.length > 1
                          ? `Planning ${activeQueryPlan.steps.length} sub-queries (${activeQueryPlan.strategy})...`
                          : webSearchEnabled 
                            ? (webSearchCount > 0 
                                ? `Found ${webSearchCount} web sources — drafting response...`
                                : 'Searching web and documents...')
                            : 'Searching documents and drafting response...'}
                      </span>
                    </div>
                  </motion.div>
                )}

                <div ref={messagesEndRef} />
              </div>

              <div className="chat-input-bar">
                <form onSubmit={handleSendQuery} className="chat-input-card">
                  {activeChat?.current_doc_id && (
                    <div className="chat-input-context-row">
                      <div className="input-context-pill">
                        <FileText className="icon-tiny" />
                        <span className="input-context-name">{activeChat.display_name || activeChat.generated_title || 'Document Active'}</span>
                      </div>
                    </div>
                  )}

                  <textarea 
                    ref={textareaRef}
                    className="chat-textarea"
                    placeholder={activeChat?.current_doc_id 
                      ? "Ask questions about this document... (Enter to send, Shift+Enter for newline)" 
                      : (webSearchEnabled 
                          ? "Search web intelligence and primary sources... (Enter to send)" 
                          : "Type a query, test a prompt, or drop a document to begin...")}
                    value={queryText}
                    onChange={(e) => {
                      setQueryText(e.target.value);
                      e.target.style.height = 'auto';
                      e.target.style.height = Math.min(e.target.scrollHeight, 160) + 'px';
                    }}
                    disabled={isGenerating}
                    rows={1}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter' && !e.shiftKey) {
                        e.preventDefault();
                        handleSendQuery();
                      }
                    }}
                  />

                  <div className="chat-input-toolbar">
                    <div className="chat-toolbar-left">
                      <motion.button 
                        id="web-search-toggle"
                        type="button"
                        className={`toolbar-toggle-btn ${webSearchEnabled ? 'active' : ''}`}
                        whileTap={{ scale: 0.97 }}
                        onClick={() => setWebSearchEnabled(!webSearchEnabled)}
                        title="Enable web search to augment document retrieval with live web sources"
                      >
                        <Globe className="icon-small" />
                        <span>Web Search</span>
                        {webSearchEnabled && <span className="toolbar-dot" />}
                      </motion.button>

                      <motion.button 
                        type="button"
                        className="toolbar-action-btn"
                        whileTap={{ scale: 0.97 }}
                        onClick={() => fileInputRef.current?.click()}
                        title="Attach document to active session"
                      >
                        <Paperclip className="icon-small" />
                        <span className="toolbar-btn-text">Attach</span>
                      </motion.button>
                    </div>

                    <div className="chat-toolbar-right">
                      <span className="input-shortcut-hint">⌘ ↵ Send</span>
                      <motion.button 
                        type="submit" 
                        className="chat-submit-btn"
                        whileTap={{ scale: 0.97 }}
                        disabled={!queryText.trim() || isGenerating}
                        title="Send query"
                      >
                        {isGenerating ? <div className="spinner-tiny" /> : <ArrowRight className="icon-small" />}
                      </motion.button>
                    </div>
                  </div>
                </form>
              </div>
            </>
          )}
      </AppShell>

      {/* Mobile-only document viewer backdrop */}
      {docViewerOpen && (
        <div
          className="citation-mobile-backdrop md:hidden"
          style={{
            position: 'fixed',
            inset: 0,
            top: '48px',
            backgroundColor: 'rgba(0, 0, 0, 0.45)',
            zIndex: 92,
          }}
          onClick={() => setDocViewerOpen(false)}
          aria-hidden="true"
        />
      )}

      {/* ── New Session Upload Modal ─────────────────────────────────────── */}
      {showNewSessionModal && (
        <div className="modal-backdrop" onClick={() => !isUploading && setShowNewSessionModal(false)}>
          <div className="modal-content modal-sm" onClick={e => e.stopPropagation()}>
            <div className="modal-header">
              <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
                <Upload className="icon text-muted" />
                <h3 className="modal-title">New Session</h3>
              </div>
              <button className="modal-close-btn" onClick={() => !isUploading && setShowNewSessionModal(false)}>
                <X className="icon" />
              </button>
            </div>

            <div className="modal-body" style={{ display: 'flex', flexDirection: 'column', gap: '12px' }}>
              <p style={{ margin: 0, fontSize: '13px', color: 'var(--color-body)', lineHeight: 1.5 }}>
                Upload a document to start a new session. The document will be indexed for semantic search and cited answers.
              </p>

              <div
                className="empty-state-upload-zone"
                style={{ padding: '32px 24px', cursor: isUploading ? 'not-allowed' : 'pointer', opacity: isUploading ? 0.6 : 1 }}
                onClick={() => !isUploading && newSessionFileInputRef.current?.click()}
                onDragOver={e => { e.preventDefault(); setNewSessionDragging(true); }}
                onDragLeave={() => setNewSessionDragging(false)}
                onDrop={e => {
                  e.preventDefault();
                  setNewSessionDragging(false);
                  const file = e.dataTransfer.files?.[0];
                  if (file && !isUploading) handleNewSessionUpload(file);
                }}
              >
                {isUploading ? (
                  <>
                    <div className="spinner" style={{ marginBottom: '8px' }} />
                    <div className="upload-zone-text">Indexing document…</div>
                  </>
                ) : (
                  <>
                    <div className="upload-zone-icon">
                      <Upload className="icon-large" />
                    </div>
                    <div className="upload-zone-text">Drag & drop or click to browse</div>
                    <div className="upload-zone-hint">PDF, DOCX, TXT · up to 50 MB</div>
                  </>
                )}
              </div>

              {uploadError && (
                <div style={{ display: 'flex', alignItems: 'center', gap: '8px', padding: '8px 12px', backgroundColor: 'rgba(239,68,68,0.08)', border: '1px solid rgba(239,68,68,0.25)', borderRadius: 'var(--radius-sm)', fontSize: '12px', color: 'var(--color-error)' }}>
                  <AlertTriangle className="icon-small" />
                  <span>{uploadError}</span>
                </div>
              )}

              <div style={{ marginTop: '4px' }}>
                <div style={{ fontSize: '11px', color: 'var(--color-body-mid)', marginBottom: '8px', textTransform: 'uppercase', letterSpacing: '0.8px', fontFamily: 'var(--font-mono)' }}>
                  Or start with sample intelligence:
                </div>
                <div style={{ display: 'flex', flexDirection: 'column', gap: '6px' }}>
                  {SAMPLE_CORPORA.map(sample => (
                    <button
                      key={sample.id}
                      type="button"
                      className="sample-modal-btn"
                      onClick={() => {
                        const file = new File([sample.content], sample.filename, { type: 'text/plain' });
                        handleNewSessionUpload(file);
                      }}
                      disabled={isUploading}
                    >
                      <FileText className="icon-tiny" />
                      <div style={{ flex: 1, minWidth: 0, textAlign: 'left' }}>
                        <div style={{ fontSize: '12px', fontWeight: 500, color: 'var(--color-ink)', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                          {sample.title}
                        </div>
                        <div style={{ fontSize: '10px', color: 'var(--color-body-mid)' }}>{sample.category}</div>
                      </div>
                      <Sparkles className="icon-tiny" style={{ color: 'var(--color-accent-sunset)' }} />
                    </button>
                  ))}
                </div>
              </div>
            </div>

            <div style={{ display: 'flex', justifyContent: 'flex-end', padding: 'var(--space-lg) var(--space-xl)', borderTop: '1px solid var(--color-hairline)' }}>
              <button className="btn outline-btn" onClick={() => !isUploading && setShowNewSessionModal(false)} disabled={isUploading}>
                Cancel
              </button>
            </div>
          </div>
        </div>
      )}
      <input
        type="file"
        ref={newSessionFileInputRef}
        style={{ display: 'none' }}
        onChange={e => { const f = e.target.files?.[0]; if (f) handleNewSessionUpload(f); }}
        accept=".pdf,.docx,.doc,.xlsx,.xls,.pptx,.ppt,.md,.html,.htm,.txt"
      />

      {/* ── Workspace Modal ──────────────────────────────────────────────── */}
      {(showCreateWorkspaceModal || showEditWorkspaceModal) && (
        <div className="modal-backdrop" onClick={() => { setShowCreateWorkspaceModal(false); setShowEditWorkspaceModal(null); }}>
          <div className="modal-container modal-sm" onClick={e => e.stopPropagation()}>
            <div className="modal-header">
              <div style={{ display: 'flex', alignItems: 'center', gap: 'var(--space-sm)' }}>
                <FolderPlus className="icon" />
                <div>
                  <h3 className="modal-title" style={{ margin: 0, fontSize: '16px' }}>
                    {showEditWorkspaceModal ? 'Edit Workspace' : 'Create Workspace'}
                  </h3>
                  <span style={{ fontSize: '12px', color: 'var(--color-body-mid)' }}>
                    Combine up to 4 sessions into a unified knowledge base
                  </span>
                </div>
              </div>
              <button type="button" className="modal-close-btn" onClick={() => { setShowCreateWorkspaceModal(false); setShowEditWorkspaceModal(null); }}>
                <X className="icon" />
              </button>
            </div>

            <form onSubmit={showEditWorkspaceModal ? handleUpdateWorkspace : handleCreateWorkspace}>
              <div className="modal-body">
                <div>
                  <label className="form-label" style={{ display: 'block', marginBottom: 'var(--space-xs)' }}>Workspace name</label>
                  <input
                    type="text"
                    className="form-input"
                    placeholder="e.g. Q3 Financial Audit"
                    value={workspaceName}
                    onChange={e => setWorkspaceName(e.target.value)}
                    required
                    style={{ width: '100%' }}
                    autoFocus
                  />
                </div>

                <div>
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 'var(--space-xs)' }}>
                    <label className="form-label">Sessions ({selectedChatIds.length}/4)</label>
                    {selectedChatIds.length >= 4 && <span style={{ fontSize: '11px', color: 'var(--color-error)' }}>Max reached</span>}
                  </div>
                  <div style={{ maxHeight: '220px', overflowY: 'auto', border: '1px solid var(--color-hairline-translucent)', borderRadius: 'var(--radius-sm)', backgroundColor: 'var(--color-canvas-soft)', padding: 'var(--space-xs)' }}>
                    {chats.filter(c => !c.is_workspace_chat).length === 0 ? (
                      <div style={{ padding: 'var(--space-md)', textAlign: 'center', fontSize: '12px', color: 'var(--color-body-mid)' }}>
                        No sessions available yet.
                      </div>
                    ) : (
                      chats.filter(c => !c.is_workspace_chat).map(c => {
                        const isSelected = selectedChatIds.includes(c.id);
                        const isDisabled = !isSelected && selectedChatIds.length >= 4;
                        const toggle = () => {
                          if (isSelected) setSelectedChatIds(prev => prev.filter(id => id !== c.id));
                          else if (!isDisabled) setSelectedChatIds(prev => [...prev, c.id]);
                        };
                        return (
                          <div key={c.id} onClick={toggle} style={{ display: 'flex', alignItems: 'center', gap: 'var(--space-sm)', padding: '8px 12px', marginBottom: 'var(--space-xxs)', borderRadius: 'var(--radius-pill)', backgroundColor: isSelected ? 'var(--color-hairline)' : 'transparent', border: `1px solid ${isSelected ? 'var(--color-hairline-translucent)' : 'transparent'}`, cursor: isDisabled ? 'not-allowed' : 'pointer', opacity: isDisabled ? 0.4 : 1, transition: 'all 150ms ease' }}>
                            <input type="checkbox" checked={isSelected} onChange={toggle} disabled={isDisabled} style={{ cursor: isDisabled ? 'not-allowed' : 'pointer', accentColor: 'var(--color-primary)', flexShrink: 0 }} />
                            <span style={{ fontSize: '13px', color: isSelected ? 'var(--color-ink)' : 'var(--color-body)', flex: 1, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                              {getChatTitle(c)}
                            </span>
                          </div>
                        );
                      })
                    )}
                  </div>
                </div>
              </div>

              <div className="modal-footer">
                <button type="button" className="btn outline-btn" onClick={() => { setShowCreateWorkspaceModal(false); setShowEditWorkspaceModal(null); }}>Cancel</button>
                <button type="submit" className="btn btn-primary" disabled={!workspaceName.trim() || isSubmittingWorkspace}>
                  <FolderPlus className="icon-small" />
                  <span>{isSubmittingWorkspace ? 'Saving…' : (showEditWorkspaceModal ? 'Update' : 'Create Workspace')}</span>
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* ── Delete Session Modal ─────────────────────────────────────────── */}
      {deleteTargetChat && (
        <div className="modal-backdrop" onClick={() => setDeleteTargetChat(null)}>
          <div className="modal-content modal-sm" onClick={e => e.stopPropagation()}>
            <div className="modal-header">
              <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
                <AlertTriangle className="icon text-danger" />
                <h3 className="modal-title">Delete Session</h3>
              </div>
              <button className="btn-icon text-btn" onClick={() => setDeleteTargetChat(null)}>
                <X className="icon" />
              </button>
            </div>

            <div className="modal-body" style={{ display: 'flex', flexDirection: 'column', gap: '12px' }}>
              <p style={{ margin: 0, color: 'var(--color-body)', fontSize: '13px', lineHeight: 1.6 }}>
                Are you sure you want to permanently delete this session?
              </p>
              <div style={{ background: 'var(--color-canvas-soft)', border: '1px solid var(--color-hairline)', borderRadius: 'var(--radius-sm)', padding: '10px 14px' }}>
                <p style={{ margin: 0, color: 'var(--color-ink)', fontWeight: 500, fontSize: '13px' }}>
                  {getChatTitle(deleteTargetChat)}
                </p>
              </div>
              <p style={{ margin: 0, color: 'var(--color-body-mid)', fontSize: '12px', lineHeight: 1.5 }}>
                All message history will be permanently removed. This cannot be undone.
              </p>
            </div>

            <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '10px', padding: 'var(--space-lg) var(--space-xl)', borderTop: '1px solid var(--color-hairline)' }}>
              <button className="btn outline-btn" onClick={() => setDeleteTargetChat(null)}>Cancel</button>
              <button className="btn danger-btn" onClick={confirmDeleteChat} style={{ display: 'inline-flex', alignItems: 'center', gap: '6px' }}>
                <Trash2 className="icon-sm" />
                <span>Delete Session</span>
              </button>
            </div>
          </div>
        </div>
      )}

    </>
  );
};

export default Dashboard;
