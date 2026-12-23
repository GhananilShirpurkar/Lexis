import React, { useState, useEffect, useRef } from 'react';
import { useLocation } from 'react-router-dom';
import { useAuth } from '../context/AuthContext';
import { useToast } from '../context/ToastContext';
import { optimisticUpdate } from '../utils/optimistic';
import apiClient from '../api/client';
import { 
  Terminal, Plus, MessageSquare, Paperclip, ArrowRight, Upload, X, Pencil,
  FileText, AlertTriangle, Trash2, CheckCircle, ChevronLeft, ChevronRight,
  Globe, ExternalLink, FolderPlus, Folder, ChevronDown, Sparkles, LexisLogo,
  Search
} from '../components/icons';

import ProfileDropdown from '../components/ProfileDropdown';
import AlertsDropdown from '../components/AlertsDropdown';
import ModelSelector from '../components/ModelSelector';
import NavigationBar from '../components/NavigationBar';
import SidebarNudgeBanner from '../components/SidebarNudgeBanner';
import MessageContent from '../components/MessageContent';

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
    <div 
      className="document-overview-card" 
      style={{
        margin: '16px 24px',
        background: 'rgba(255, 255, 255, 0.03)',
        backdropFilter: 'blur(12px)',
        border: '1px solid rgba(255, 255, 255, 0.08)',
        borderRadius: '12px',
        padding: '16px',
        boxShadow: '0 4px 30px rgba(0, 0, 0, 0.2)',
        display: 'flex',
        flexDirection: 'column',
        gap: '12px'
      }}
    >
      <div 
        style={{
          display: 'flex',
          justifyContent: 'space-between',
          alignItems: 'center',
          cursor: 'pointer',
          userSelect: 'none'
        }}
        onClick={() => setIsCollapsed(!isCollapsed)}
      >
        <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
          <div 
            style={{
              padding: '6px',
              borderRadius: '8px',
              backgroundColor: 'rgba(246, 141, 31, 0.1)',
              color: '#f68d1f',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center'
            }}
          >
            <FileText className="icon-small" />
          </div>
          <div>
            <div style={{ fontSize: '13px', fontWeight: '600', color: 'var(--color-ink)' }}>
              Document Overview
            </div>
            {title && (
              <div style={{ fontSize: '11px', color: 'var(--color-body-mid)', marginTop: '2px' }}>
                AI Refined Title: <span style={{ fontWeight: '500', color: 'var(--color-ink)' }}>{title}</span>
              </div>
            )}
          </div>
        </div>

        <div style={{ display: 'flex', alignItems: 'center', gap: '12px' }} onClick={e => e.stopPropagation()}>
          {status === 'generating' && (
            <span 
              style={{
                display: 'inline-flex',
                alignItems: 'center',
                gap: '4px',
                fontSize: '11px',
                padding: '3px 8px',
                borderRadius: '12px',
                backgroundColor: 'rgba(246, 141, 31, 0.15)',
                color: '#f68d1f',
                fontWeight: '500'
              }}
            >
              <div 
                className="pulse-dot" 
                style={{
                  width: '6px',
                  height: '6px',
                  borderRadius: '50%',
                  backgroundColor: '#f68d1f'
                }}
              />
              Generating Summary...
            </span>
          )}
          {status === 'completed' && (
            <span 
              style={{
                fontSize: '11px',
                padding: '3px 8px',
                borderRadius: '12px',
                backgroundColor: 'rgba(16, 185, 129, 0.15)',
                color: 'var(--color-accent-green)',
                fontWeight: '500'
              }}
            >
              Ready
            </span>
          )}
          {status === 'failed' && (
            <span 
              style={{
                fontSize: '11px',
                padding: '3px 8px',
                borderRadius: '12px',
                backgroundColor: 'rgba(239, 68, 68, 0.15)',
                color: 'var(--color-error)',
                fontWeight: '500'
              }}
            >
              Generation Failed
            </span>
          )}
          {status === 'pending' && (
            <span 
              style={{
                fontSize: '11px',
                padding: '3px 8px',
                borderRadius: '12px',
                backgroundColor: 'var(--color-canvas-soft)',
                color: 'var(--color-body-mid)',
                fontWeight: '500'
              }}
            >
              Queued
            </span>
          )}

          <button 
            className="btn-ghost" 
            style={{ padding: '4px', color: 'var(--color-body-mid)', display: 'flex', alignItems: 'center', justifyContent: 'center' }}
            onClick={() => setIsCollapsed(!isCollapsed)}
          >
            {isCollapsed ? <ChevronDown className="icon-small" /> : <ChevronLeft className="icon-small" style={{ transform: 'rotate(-90deg)' }} />}
          </button>
        </div>
      </div>

      {!isCollapsed && (
        <div 
          style={{
            borderTop: '1px solid rgba(255, 255, 255, 0.06)',
            paddingTop: '12px',
            fontSize: '13px',
            lineHeight: '1.6',
            color: 'var(--color-body)'
          }}
        >
          {status === 'generating' && (
            <div style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
              <div style={{ height: '14px', width: '100%', background: 'rgba(255,255,255,0.06)', borderRadius: '4px', animation: 'skeleton-pulse 1.5s infinite' }}></div>
              <div style={{ height: '14px', width: '85%', background: 'rgba(255,255,255,0.06)', borderRadius: '4px', animation: 'skeleton-pulse 1.5s infinite' }}></div>
              <div style={{ height: '14px', width: '60%', background: 'rgba(255,255,255,0.06)', borderRadius: '4px', animation: 'skeleton-pulse 1.5s infinite' }}></div>
            </div>
          )}
          {status === 'pending' && (
            <div style={{ color: 'var(--color-body-mid)', fontStyle: 'italic' }}>
              Summary request has been queued and will begin shortly...
            </div>
          )}
          {status === 'failed' && (
            <div style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
              <div style={{ color: 'var(--color-error)' }}>
                {summary || "An error occurred while generating the document overview summary."}
              </div>
              <button 
                className="btn-ghost"
                onClick={onRegenerate}
                style={{
                  alignSelf: 'flex-start',
                  fontSize: '12px',
                  padding: '6px 12px',
                  borderRadius: '6px',
                  backgroundColor: 'rgba(255, 255, 255, 0.05)',
                  border: '1px solid rgba(255, 255, 255, 0.1)',
                  color: 'var(--color-ink)',
                  display: 'flex',
                  alignItems: 'center',
                  gap: '6px'
                }}
              >
                <Sparkles className="icon-tiny" />
                Retry Summary Generation
              </button>
            </div>
          )}
          {status === 'completed' && (
            <div style={{ display: 'flex', flexDirection: 'column', gap: '12px' }}>
              <div style={{ whiteSpace: 'pre-wrap', color: 'var(--color-body)' }}>{summary}</div>
              <div 
                style={{ 
                  display: 'flex', 
                  justifyContent: 'space-between', 
                  alignItems: 'center', 
                  borderTop: '1px solid rgba(255,255,255,0.04)',
                  paddingTop: '10px',
                  marginTop: '4px'
                }}
              >
                <span style={{ fontSize: '11px', color: 'var(--color-body-mid)' }}>
                  Auto-named based on analyzed themes.
                </span>
                <button 
                  className="btn-ghost"
                  onClick={(e) => { e.stopPropagation(); onRegenerate(); }}
                  style={{
                    fontSize: '11px',
                    padding: '4px 8px',
                    borderRadius: '4px',
                    color: 'var(--color-body-mid)',
                    display: 'flex',
                    alignItems: 'center',
                    gap: '4px',
                    cursor: 'pointer'
                  }}
                  title="Regenerate the overview summary and chat title using LLM"
                >
                  <Sparkles className="icon-tiny" />
                  Regenerate
                </button>
              </div>
            </div>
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

  // Form states
  const [queryText, setQueryText] = useState('');
  const [provider, setProvider] = useState(() => {
    const saved = localStorage.getItem('lexis_selected_model');
    return saved === 'groq' ? 'groq' : 'gemini';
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
      
      showUploadSuccess(`Indexed successfully: ${res.data.filename}`);

      // 1. Immediately activate document workspace with document info from upload response
      const updatedChat = {
        ...targetChat,
        current_doc_id: res.data.id,
        display_name: res.data.filename || targetChat.display_name,
        title: targetChat.title === 'New Chat' ? res.data.filename : targetChat.title,
        summary_status: 'generating'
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

      showUploadSuccess(`Indexed successfully: ${res.data.filename}`);
      setShowNewSessionModal(false);

      // 1. Immediately activate document workspace with document info from upload response
      const updatedChat = {
        ...newChat,
        current_doc_id: res.data.id,
        display_name: res.data.filename || newChat.display_name,
        title: newChat.title === 'New Session' ? res.data.filename : newChat.title,
        summary_status: 'generating'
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
                    content: `⚠️ ${data.message || 'Failed to generate response, please try again'}`,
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
      console.error('Streaming response failed', err);
      setIsGenerating(false);
      setMessages(prev => [
        ...prev,
        { role: 'assistant', content: `⚠️ CONNECTION FAILURE: ${err.message || 'Unable to generate LLM response. Verify server status.'}`, is_error: true, created_at: new Date() }
      ]);
      setStreamedResponse('');
    }
  };

  return (
    <div className="app-shell">
      <NavigationBar 
        currentModel={provider} 
        onModelChange={setProvider} 
        customNotifications={notifications}
        onCustomDismiss={handleDismissNotification}
        sidebarOpen={sidebarOpen}
        onToggleSidebar={() => setSidebarOpen(!sidebarOpen)}
      />

      <div className={`workspace-layout ${activeChat ? 'has-active-chat' : ''}`}>
        {/* Mobile sidebar backdrop */}
        {sidebarOpen && (
          <div 
            className="sidebar-mobile-backdrop md:hidden"
            onClick={() => setSidebarOpen(false)}
            aria-hidden="true"
            style={{
              position: 'fixed',
              inset: 0,
              top: '60px',
              backgroundColor: 'rgba(0, 0, 0, 0.4)',
              backdropFilter: 'blur(2px)',
              zIndex: 85,
            }}
          />
        )}

        <aside className={`sidebar-panel ${sidebarOpen ? 'open-mobile' : 'collapsed'}`}>
          <div className="sidebar-section-header">
            <span>{sidebarOpen && "Sessions"}</span>
            <button className="btn-ghost" onClick={() => setSidebarOpen(!sidebarOpen)} title="Toggle Rail">
              {sidebarOpen ? <ChevronLeft className="icon" /> : <ChevronRight className="icon" />}
            </button>
          </div>

          <div className="sidebar-actions-row">
            <button 
              ref={newChatBtnRef} 
              className="sidebar-action-btn primary" 
              onClick={handleCreateChat} 
              title="New Session (⌘N)"
            >
              <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
                <Plus className="icon-small" />
                {sidebarOpen && <span>New Session</span>}
              </div>
              {sidebarOpen && <kbd className="sidebar-shortcut-kbd">⌘N</kbd>}
            </button>
            <button 
              className="sidebar-action-btn secondary" 
              onClick={() => {
                setWorkspaceName('');
                setSelectedChatIds([]);
                setShowCreateWorkspaceModal(true);
              }}
              title="Create Workspace"
              aria-label="Create Workspace"
            >
              <FolderPlus className="icon-small" />
            </button>
          </div>

          {sidebarOpen && (
            <div className="sidebar-search-box">
              <Search className="icon-tiny sidebar-search-icon" />
              <input
                ref={sidebarSearchInputRef}
                type="text"
                className="sidebar-search-input"
                placeholder="Search sessions... (⌘K)"
                value={sidebarSearchQuery}
                onChange={(e) => setSidebarSearchQuery(e.target.value)}
              />
              {sidebarSearchQuery ? (
                <button
                  type="button"
                  className="sidebar-search-clear"
                  onClick={() => setSidebarSearchQuery('')}
                  title="Clear search"
                >
                  <X className="icon-tiny" />
                </button>
              ) : (
                <kbd className="sidebar-search-kbd">⌘K</kbd>
              )}
            </div>
          )}

          {sidebarOpen && <SidebarNudgeBanner />}

          {sidebarOpen && (
            <div ref={sidebarSessionListRef} className="sidebar-session-list">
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
                    <div className="sidebar-empty">
                      {sidebarSearchQuery.trim()
                        ? `No sessions matching "${sidebarSearchQuery}"`
                        : 'No sessions yet. Start with "+ New Session" above.'}
                    </div>
                  );
                }

                return groupChatsByPeriod(displayedChats).map(group => (
                  <div key={group.title} className="sidebar-group">
                    <div className="sidebar-group-label">{group.title}</div>
                    <div className="sidebar-group-items">
                      {group.items.map(chat => {
                        const docType = getChatDocType(chat);
                        return (
                          <div
                            key={chat.id}
                            className={`sidebar-session-item ${activeChat?.id === chat.id ? 'active' : ''} ${chat.isOptimistic ? 'is-optimistic' : ''} sidebar-session-item-hoverable`}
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
                                  className="text-input"
                                  value={renamingValue}
                                  onChange={e => setRenamingValue(e.target.value)}
                                  maxLength={60}
                                  style={{ flex: 1, height: '26px', fontSize: '12px', padding: '2px 8px' }}
                                  onBlur={() => setRenamingChatId(null)}
                                  onKeyDown={e => e.key === 'Escape' && setRenamingChatId(null)}
                                />
                                <button type="submit" className="btn-ghost" style={{ color: 'var(--color-accent-green)', padding: '2px' }} title="Save">✓</button>
                              </form>
                            ) : (
                              <>
                                {docType ? (
                                  <FileText className={`icon-small session-item-icon session-doc-icon ${docType.toLowerCase()}`} />
                                ) : (
                                  <MessageSquare className="icon-small session-item-icon" />
                                )}
                                <div className="session-item-content">
                                  <div className="session-item-header-row">
                                    <div className="session-item-name">{getChatTitle(chat)}</div>
                                    {docType && (
                                      <span className={`session-doc-badge ${docType.toLowerCase()}`}>
                                        {docType}
                                      </span>
                                    )}
                                  </div>
                                  {chat.created_at && (
                                    <div className="session-item-time">
                                      {formatRelativeTime(chat.created_at)}
                                    </div>
                                  )}
                                </div>
                                {chat.isOptimistic ? (
                                  <span className="session-item-optimistic">creating...</span>
                                ) : (
                                  <div className="sidebar-item-actions">
                                    <button
                                      className="sidebar-item-action-btn"
                                      onClick={(e) => startSidebarRename(chat, e)}
                                      title="Rename"
                                    >
                                      <Pencil className="icon-tiny" />
                                    </button>
                                    <button
                                      className="sidebar-item-action-btn delete"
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
                  </div>
                ));
              })()}
            </div>
          )}

          {sidebarOpen && (
            <div className="sidebar-workspaces-section">
              <div className="sidebar-section-header">
                <span style={{ display: 'flex', alignItems: 'center', gap: 'var(--space-xs)' }}>
                  <FolderPlus className="icon-small" /> WORKSPACES ({workspaces.length})
                </span>
                {workspaces.length > 0 && (
                  <button 
                    className="btn-ghost" 
                    onClick={() => {
                      setWorkspaceName('');
                      setSelectedChatIds([]);
                      setShowCreateWorkspaceModal(true);
                    }}
                    title="Create Workspace"
                    style={{ padding: '2px 4px', color: 'var(--color-body-mid)' }}
                  >
                    <Plus className="icon-tiny" />
                  </button>
                )}
              </div>

              {workspaces.length === 0 ? (
                <div className="sidebar-workspace-feature-card">
                  <div className="workspace-feature-header">
                    <div className="workspace-feature-icon-box">
                      <Folder className="icon-small" />
                    </div>
                    <div className="workspace-feature-text">
                      <div className="workspace-feature-title">Multi-Doc Synthesis</div>
                      <div className="workspace-feature-desc">
                        Cross-reference and analyze up to 4 documents in a shared intelligence context.
                      </div>
                    </div>
                  </div>
                  <button 
                    type="button" 
                    className="workspace-feature-btn"
                    onClick={() => {
                      setWorkspaceName('');
                      setSelectedChatIds([]);
                      setShowCreateWorkspaceModal(true);
                    }}
                  >
                    <Plus className="icon-tiny" />
                    <span>Create Workspace</span>
                  </button>
                </div>
              ) : (
                <div className="sidebar-session-list" style={{ marginTop: 'var(--space-xs)' }}>
                  {workspaces.map(ws => {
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
                      <div key={ws.id} style={{ marginBottom: 'var(--space-xs)', border: '1px solid var(--color-hairline)', borderRadius: 'var(--radius-sm)', backgroundColor: 'var(--color-canvas-soft)', overflow: 'hidden' }}>
                        <div 
                          style={{ padding: '8px 12px', display: 'flex', alignItems: 'center', justifyContent: 'space-between', cursor: 'pointer', backgroundColor: 'rgba(255,255,255,0.02)' }}
                          onClick={toggleCollapse}
                        >
                          <div style={{ display: 'flex', alignItems: 'center', gap: 'var(--space-xs)', fontSize: '13px', color: 'var(--color-ink)', fontWeight: 400 }}>
                            <Folder className="icon-small" style={{ color: 'var(--color-body-mid)' }} />
                            <span>{ws.name}</span>
                            <span style={{ fontSize: '11px', color: 'var(--color-body-mid)' }}>({ws.member_chats?.length || 0}/4)</span>
                          </div>
                          <div style={{ display: 'flex', alignItems: 'center', gap: 'var(--space-xxs)' }} onClick={e => e.stopPropagation()}>
                            <button 
                              className="btn-ghost"
                              style={{ padding: '2px 4px', color: 'var(--color-body-mid)' }}
                              onClick={() => {
                                setShowEditWorkspaceModal(ws);
                                setWorkspaceName(ws.name);
                                setSelectedChatIds(ws.member_chats?.map(c => c.id) || []);
                              }}
                              title="Edit Workspace"
                            >
                              <Pencil className="icon-tiny" />
                            </button>
                            <button 
                              className="btn-ghost"
                              style={{ padding: '2px 4px', color: 'var(--color-error)' }}
                              onClick={() => handleDeleteWorkspace(ws.id)}
                              title="Delete Workspace"
                            >
                              <Trash2 className="icon-tiny" />
                            </button>
                            <button className="btn-ghost" style={{ padding: '2px', color: 'var(--color-body-mid)' }} onClick={toggleCollapse}>
                              {isCollapsed ? <ChevronRight className="icon-tiny" /> : <ChevronDown className="icon-tiny" />}
                            </button>
                          </div>
                        </div>

                        {!isCollapsed && (
                          <div style={{ padding: '4px 6px', borderTop: '1px solid var(--color-hairline)', display: 'flex', flexDirection: 'column', gap: '2px' }}>
                            {ws.workspace_chat && (
                              <div 
                                className={`sidebar-session-item ${activeChat?.id === ws.workspace_chat.id ? 'active' : ''}`}
                                style={{ margin: '2px 0', borderLeft: '2px solid var(--color-primary)' }}
                                onClick={() => selectChat(ws.workspace_chat)}
                              >
                                <Sparkles className="icon-small" style={{ color: 'var(--color-ink)' }} />
                                <span className="session-item-name" style={{ color: 'var(--color-ink)' }}>
                                  {getChatTitle(ws.workspace_chat)}
                                </span>
                              </div>
                            )}

                            {ws.member_chats?.map(mChat => (
                              <div 
                                key={mChat.id}
                                className={`sidebar-session-item ${activeChat?.id === mChat.id ? 'active' : ''}`}
                                style={{ paddingLeft: '20px', fontSize: '12px' }}
                                onClick={() => selectChat(mChat)}
                              >
                                <FileText className="icon-tiny" style={{ color: 'var(--color-body-mid)' }} />
                                <span className="session-item-name">{getChatTitle(mChat)}</span>
                              </div>
                            ))}
                          </div>
                        )}
                      </div>
                    );
                  })}
                </div>
              )}
            </div>
          )}

        </aside>

        <main className="main-content-area">
          {/* Header Bar - only when active with messages or document */}
          {(!(!activeChat?.current_doc_id && messages.length === 0 && !streamedResponse)) && (
            <div className="section-label-bar">
              {activeChat && (
                <button 
                  type="button" 
                  className="btn-ghost mobile-back-btn md:hidden"
                  onClick={() => setActiveChat(null)}
                  title="Back to session list"
                  aria-label="Back to session list"
                  style={{ marginRight: '8px', padding: '4px', color: 'var(--color-ink)', display: 'flex', alignItems: 'center' }}
                >
                  <ChevronLeft className="icon" />
                </button>
              )}
              <div className="label-title" style={{ overflow: 'hidden' }}>
                <span style={{
                  overflow: 'hidden',
                  textOverflow: 'ellipsis',
                  whiteSpace: 'nowrap',
                  maxWidth: '100%',
                  fontFamily: 'var(--font-sans)',
                  fontWeight: 400,
                  fontSize: '14px',
                  letterSpacing: 0,
                  textTransform: 'none',
                  color: 'var(--color-ink)',
                }}>
                  {activeChat ? getChatTitle(activeChat) : 'New Session'}
                </span>
              </div>
            </div>
          )}

          <input 
            type="file" 
            ref={fileInputRef} 
            style={{ display: 'none' }} 
            onChange={handleFileUpload}
            accept=".pdf,.docx,.doc,.xlsx,.xls,.pptx,.ppt,.md,.html,.htm,.txt"
          />

          {isUploading && (
            <div style={{ padding: '12px 24px', backgroundColor: 'var(--color-canvas-soft)', color: 'var(--color-body)', display: 'flex', alignItems: 'center', gap: '12px', fontSize: '12px', borderBottom: '1px solid var(--color-hairline)' }}>
              <div className="spinner"></div>
              <span>Indexing document — building vector embeddings...</span>
            </div>
          )}

          {uploadError && (
            <div style={{ padding: '10px 24px', backgroundColor: 'rgba(239,68,68,0.08)', color: 'var(--color-error)', borderBottom: '1px solid rgba(239,68,68,0.25)', fontWeight: '500', fontSize: '12px', display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: '8px' }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                <AlertTriangle className="icon-small" />
                <span>Upload failed: {uploadError}</span>
              </div>
              <button
                type="button"
                onClick={() => setUploadError('')}
                style={{ background: 'transparent', border: 'none', color: 'inherit', cursor: 'pointer', padding: '2px 6px', fontSize: '14px', lineHeight: 1, opacity: 0.7, borderRadius: '4px' }}
                title="Dismiss"
                aria-label="Dismiss upload error"
              >
                ✕
              </button>
            </div>
          )}

          {uploadSuccess && (
            <div style={{ padding: '10px 24px', backgroundColor: 'rgba(16,185,129,0.08)', color: 'var(--color-accent-green)', borderBottom: '1px solid rgba(16,185,129,0.25)', fontSize: '12px', display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: '8px' }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                <CheckCircle className="icon-small" />
                <span>Document indexed: {uploadSuccess}</span>
              </div>
              <button
                type="button"
                onClick={() => setUploadSuccess('')}
                style={{ background: 'transparent', border: 'none', color: 'inherit', cursor: 'pointer', padding: '2px 6px', fontSize: '14px', lineHeight: 1, opacity: 0.7, borderRadius: '4px' }}
                title="Dismiss"
                aria-label="Dismiss upload success"
              >
                ✕
              </button>
            </div>
          )}

          {/* 1. Empty State: Centered Research Hub (Claude / Perplexity style) */}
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
              <div className="chat-feed">
                {activeChat?.current_doc_id && (
                  <DocumentOverview 
                    activeChat={activeChat} 
                    onRegenerate={handleRegenerateSummary}
                  />
                )}

                {messages.map((m, idx) => (
                  <div 
                    key={idx} 
                    className={`message-bubble ${m.role === 'user' ? 'message-bubble-user' : m.is_error ? 'message-bubble-error' : 'message-bubble-assistant'}`}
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
                        onCitationClick={(cit) => setCitationPanel(cit)} 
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
                        <div style={{ marginTop: '10px', display: 'flex', flexDirection: 'column', gap: '8px' }}>
                          <div style={{ display: 'flex', alignItems: 'center', gap: '6px', flexWrap: 'wrap' }}>
                            {rMeta && (
                              <div
                                style={{
                                  display: 'inline-flex',
                                  alignItems: 'center',
                                  gap: '6px',
                                  padding: '2px 8px',
                                  borderRadius: '9999px',
                                  border: '1px solid var(--color-hairline)',
                                  backgroundColor: 'var(--color-canvas-soft)',
                                  color: 'var(--color-body-mid)',
                                  fontSize: '10px',
                                  fontFamily: 'var(--font-mono)',
                                  letterSpacing: '0.2px',
                                }}
                                title={`Dense: ${rMeta.dense_count ?? 0} · BM25: ${rMeta.bm25_count ?? 0}${rMeta.reranked ? ' · Cross-Encoder Reranked' : ''}${rMeta.dense_skipped_reason ? ` · Fallback (${rMeta.dense_skipped_reason})` : ''}`}
                              >
                                <span>{modeLabel}</span>
                                {rMeta.reranked && <span>· Reranked</span>}
                              </div>
                            )}
                            {cMeta?.hit && (
                              <div
                                style={{
                                  display: 'inline-flex',
                                  alignItems: 'center',
                                  gap: '5px',
                                  padding: '2px 8px',
                                  borderRadius: '9999px',
                                  border: '1px solid rgba(16, 185, 129, 0.35)',
                                  backgroundColor: 'rgba(16, 185, 129, 0.08)',
                                  color: 'var(--color-accent-green)',
                                  fontSize: '10px',
                                  fontFamily: 'var(--font-mono)',
                                  letterSpacing: '0.2px',
                                }}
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
                                onClick={() => setExpandedPlanIds(prev => {
                                  const next = new Set(prev);
                                  if (next.has(planKey)) next.delete(planKey);
                                  else next.add(planKey);
                                  return next;
                                })}
                                style={{
                                  display: 'inline-flex',
                                  alignItems: 'center',
                                  gap: '5px',
                                  padding: '2px 8px',
                                  borderRadius: '9999px',
                                  border: '1px solid rgba(255, 122, 23, 0.35)',
                                  backgroundColor: 'rgba(255, 122, 23, 0.08)',
                                  color: 'var(--color-accent-sunset)',
                                  fontSize: '10px',
                                  fontFamily: 'var(--font-mono)',
                                  letterSpacing: '0.2px',
                                  cursor: 'pointer',
                                }}
                                title={qPlan.reasoning || 'View multi-step query plan'}
                              >
                                <span>Plan · {qPlan.steps.length} steps ({qPlan.strategy})</span>
                              </button>
                            )}
                          </div>
                          {hasMultiStepPlan && isPlanExpanded && (
                            <div
                              style={{
                                padding: '10px 12px',
                                borderRadius: '8px',
                                border: '1px solid var(--color-hairline)',
                                backgroundColor: 'var(--color-canvas-soft)',
                                fontSize: '11px',
                                color: 'var(--color-body)',
                                display: 'flex',
                                flexDirection: 'column',
                                gap: '6px',
                              }}
                            >
                              <div style={{ color: 'var(--color-body-mid)', fontFamily: 'var(--font-mono)', fontSize: '10px' }}>
                                {qPlan.reasoning} · planner: {qPlan.planner}
                              </div>
                              {qPlan.steps.map((step) => (
                                <div key={step.id} style={{ display: 'flex', alignItems: 'baseline', gap: '8px' }}>
                                  <span style={{ color: 'var(--color-accent-sunset)', fontFamily: 'var(--font-mono)', fontSize: '10px' }}>
                                    #{step.id}
                                  </span>
                                  <span style={{ flex: 1 }}>
                                    <strong>{step.purpose}:</strong> {step.query}
                                  </span>
                                  <span style={{ fontSize: '9px', fontFamily: 'var(--font-mono)', color: 'var(--color-body-mid)', textTransform: 'uppercase' }}>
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
                  </div>
                ))}

                {streamedResponse && (
                  <div 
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
                      onCitationClick={(cit) => setCitationPanel(cit)} 
                    />
                    <span className="streaming-cursor">█</span>
                  </div>
                )}

                {isGenerating && !streamedResponse && (
                  <div 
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
                      <span style={{ fontSize: '12px', fontWeight: '700', letterSpacing: '0.5px' }}>
                        {activeQueryPlan && activeQueryPlan.steps?.length > 1
                          ? `PLANNING ${activeQueryPlan.steps.length} SUB-QUERIES (${activeQueryPlan.strategy.toUpperCase()})...`
                          : webSearchEnabled 
                            ? (webSearchCount > 0 
                                ? `WEB SEARCH COMPLETE (${webSearchCount} sources) • GENERATING RESPONSE...`
                                : 'SEARCHING WEB & VECTOR INDEX...')
                            : 'SEARCHING VECTOR INDEX & GENERATING RESPONSE...'}
                      </span>
                    </div>
                  </div>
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
                      <button
                        id="web-search-toggle"
                        type="button"
                        className={`toolbar-toggle-btn ${webSearchEnabled ? 'active' : ''}`}
                        onClick={() => setWebSearchEnabled(!webSearchEnabled)}
                        title="Enable web search to augment document retrieval with live web sources"
                      >
                        <Globe className="icon-small" />
                        <span>Web Search</span>
                        {webSearchEnabled && <span className="toolbar-dot" />}
                      </button>

                      <button
                        type="button"
                        className="toolbar-action-btn"
                        onClick={() => fileInputRef.current?.click()}
                        title="Attach document to active session"
                      >
                        <Paperclip className="icon-small" />
                        <span className="toolbar-btn-text">Attach</span>
                      </button>
                    </div>

                    <div className="chat-toolbar-right">
                      <span className="input-shortcut-hint">⌘ ↵ Send</span>
                      <button 
                        type="submit" 
                        className="chat-submit-btn"
                        disabled={!queryText.trim() || isGenerating}
                        title="Send query"
                      >
                        {isGenerating ? <div className="spinner-tiny" /> : <ArrowRight className="icon-small" />}
                      </button>
                    </div>
                  </div>
                </form>
              </div>
            </>
          )}
        </main>

        {/* ── Citation Sibling Panel (compresses chat feed on desktop) ──────── */}
        <aside
          className={`citation-panel ${citationPanel ? 'open-mobile' : 'collapsed'}`}
          role="complementary"
          aria-label="Citation source panel"
        >
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', padding: '12px 16px', borderBottom: '1px solid var(--color-hairline)', flexShrink: 0 }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
              <FileText className="icon-small" style={{ color: 'var(--color-body-mid)' }} />
              <span style={{ fontSize: '13px', fontWeight: 500, color: 'var(--color-ink)' }}>Source</span>
            </div>
            <button className="btn-ghost" onClick={() => setCitationPanel(null)} aria-label="Close source panel">
              <X className="icon-small" />
            </button>
          </div>

          {citationPanel && (
            <div style={{ flex: 1, overflowY: 'auto', padding: '16px' }}>
              <div style={{ marginBottom: '12px' }}>
                <p style={{ margin: 0, fontSize: '13px', fontWeight: 500, color: 'var(--color-ink)', wordBreak: 'break-word' }}>
                  {citationPanel.doc_filename || citationPanel.document_name || 'Source Document'}
                </p>
                {citationPanel.page_number && (
                  <p style={{ margin: '4px 0 0', fontSize: '11px', color: 'var(--color-body-mid)', fontFamily: 'var(--font-mono)' }}>
                    Page {citationPanel.page_number}
                  </p>
                )}
              </div>
              <div style={{
                backgroundColor: 'var(--color-canvas-soft)',
                border: '1px solid var(--color-hairline)',
                borderRadius: 'var(--radius-sm)',
                padding: '12px',
                fontSize: '13px',
                color: 'var(--color-body)',
                lineHeight: 1.6,
                whiteSpace: 'pre-wrap',
                wordBreak: 'break-word',
              }}>
                {citationPanel.excerpt || citationPanel.content || 'No excerpt available for this citation.'}
              </div>
            </div>
          )}
        </aside>
      </div>

      {/* Mobile-only citation backdrop overlay with blur/dim */}
      {citationPanel && (
        <div
          className="citation-mobile-backdrop md:hidden"
          style={{
            position: 'fixed',
            inset: 0,
            top: '60px',
            backgroundColor: 'rgba(0, 0, 0, 0.4)',
            backdropFilter: 'blur(2px)',
            zIndex: 92,
          }}
          onClick={() => setCitationPanel(null)}
          aria-hidden="true"
        />
      )}

      {/* Desktop click-outside overlay */}
      {citationPanel && (
        <div
          className="citation-desktop-backdrop hidden md:block"
          style={{ position: 'fixed', inset: 0, zIndex: 39 }}
          onClick={() => setCitationPanel(null)}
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

      <footer className="footer-bar">
        <div className="footer-left">
          <span className="footer-brand">Lexis</span>
          <span className="footer-sep">/</span>
          <span>Isolated Tenant Storage</span>
        </div>
        <div className="footer-right">
          <span className="footer-status-pill">
            <span className="status-live-indicator" />
            Vector Engine Active
          </span>
        </div>
      </footer>
    </div>
  );
};

export default Dashboard;
