import { useState, useRef, useEffect } from "react";
import { motion, AnimatePresence } from "framer-motion";
import {
  sendMessage as sendChatMessage,
  fetchConversations,
  fetchConversationMessages,
  deleteConversation,
  ConversationSummary,
} from "../../../api/chat";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "../ui/alert-dialog";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "../ui/dropdown-menu";
import {
  Leaf,
  Plus,
  Clock,
  ChevronRight,
  Paperclip,
  Mic,
  Send,
  Download,
  Settings,
  Languages,
  X,
  AlertTriangle,
  CheckCircle2,
  FlaskConical,
  Sprout,
  MessageSquare,
  Menu,
  MicOff,
  ImageIcon,
  Sun,
  Moon,
  LogOut,
  Home,
  Trash2,
  Loader2,
} from "lucide-react";
import { useTheme } from "../../context/ThemeContext";
import { useAuth } from "../../context/AuthContext";
import { useNavigate } from "react-router-dom";
import "../../../styles/chatbot.css";

interface SpeechRecognitionResultLike {
  readonly length: number;
  readonly [index: number]: { readonly transcript: string };
}

interface SpeechRecognitionEventLike {
  resultIndex: number;
  results: ArrayLike<SpeechRecognitionResultLike>;
}

interface SpeechRecognitionLike {
  lang: string;
  continuous: boolean;
  interimResults: boolean;
  onresult: ((event: SpeechRecognitionEventLike) => void) | null;
  onerror: ((event: { error: string }) => void) | null;
  onend: (() => void) | null;
  start: () => void;
  stop: () => void;
  abort: () => void;
}

type SpeechRecognitionConstructor = new () => SpeechRecognitionLike;

declare global {
  interface Window {
    SpeechRecognition?: SpeechRecognitionConstructor;
    webkitSpeechRecognition?: SpeechRecognitionConstructor;
  }
}

const fmtTime = (t: string) =>
  t.includes("T")
    ? new Date(t).toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit" })
    : t;

/* ─── Types ─────────────────────────────────────────────── */
type Lang = "en" | "hi";

interface ChatMessage {
  id: string;
  role: "user" | "ai";
  type: "text" | "image" | "recommendation";
  text?: string;
  textHindi?: string;
  imageFile?: string;
  recommendation?: Recommendation;
  timestamp: string;
}

interface Recommendation {
  diagnosis: string;
  diagnosisHindi?: string;
  confidence: number;
  treatment: TreatmentStep[];
  dosage: string;
  dosageHindi?: string;
  warning: string;
  warningHindi?: string;
  followUp: string;
  followUpHindi?: string;
}

interface TreatmentStep {
  step: number;
  action: string;
  actionHindi?: string;
  detail: string;
  detailHindi?: string;
}

function formatSublabel(dateStr: string) {
  if (!dateStr) return "";
  const isoStr = dateStr.endsWith("Z") || dateStr.includes("+") ? dateStr : dateStr + "Z";
  const date = new Date(isoStr);
  if (isNaN(date.getTime())) return "";
  const now = new Date();
  const diffDays = Math.floor((now.getTime() - date.getTime()) / (1000 * 3600 * 24));
  if (diffDays <= 0) return "Today";
  if (diffDays === 1) return "Yesterday";
  if (diffDays < 7) return `${diffDays} days ago`;
  return date.toLocaleDateString("en-IN", { month: "short", day: "numeric" });
}



const LABELS: Record<Lang, Record<string, string>> = {
  en: {
    newConsult: "+ New Consultation",
    recentHistory: "Recent History",
    language: "हिन्दी",
    settings: "Settings",
    online: "Online",
    export: "Export Advice",
    placeholder: "Describe your crop issue or upload a photo...",
    you: "You",
    krishi: "Krishi AI",
    diagnosis: "Diagnosis",
    treatment: "Recommended Treatment",
    dosage: "Dosage / Acre",
    warning: "Safety Warning",
    followUp: "Follow-Up",
    confidence: "Confidence",
    attach: "Attach photo",
    voice: "Voice query",
    logout: "Log Out",
    home: "Home",
    retry: "Try again",
    loadingHistory: "Loading consultations...",
    noHistory: "No saved consultations",
    historyError: "Couldn't load your consultations.",
    deleteError: "Couldn't delete this consultation.",
    deleteTitle: "Delete consultation?",
    deleteDescription: "This will permanently remove {{title}} from your recent history.",
    cancel: "Cancel",
    delete: "Delete",
    loadingConversation: "Loading conversation...",
    typing: "Krishi AI is responding",
    conversationError: "Couldn't open this conversation.",
    sendError: "Your message couldn't be sent. Check your connection and try again.",
    imageError: "The photo couldn't be sent. Check your connection and try again.",
    voiceUnavailable: "Voice input isn't supported in this browser.",
    voiceError: "Voice input couldn't start. Check microphone permission and try again.",
    stopVoice: "Stop voice input",
    themeToggle: "Toggle theme",
    openHistory: "Open conversation history",
    deleteConversation: "Delete consultation",
  },
  hi: {
    newConsult: "+ नई परामर्श",
    recentHistory: "हाल का इतिहास",
    language: "English",
    settings: "सेटिंग्स",
    online: "ऑनलाइन",
    export: "सलाह निर्यात करें",
    placeholder: "अपनी फसल समस्या बताएं या फ़ोटो अपलोड करें...",
    you: "आप",
    krishi: "कृषि AI",
    diagnosis: "निदान",
    treatment: "अनुशंसित उपचार",
    dosage: "खुराक / एकड़",
    warning: "सुरक्षा चेतावनी",
    followUp: "अनुवर्ती",
    confidence: "विश्वास",
    attach: "फ़ोटो संलग्न करें",
    voice: "आवाज़ क्वेरी",
    logout: "लॉग आउट",
    home: "मुख्य पृष्ठ",
    retry: "फिर कोशिश करें",
    loadingHistory: "परामर्श लोड हो रहे हैं...",
    noHistory: "कोई सहेजा हुआ परामर्श नहीं है",
    historyError: "आपके परामर्श लोड नहीं हो सके।",
    deleteError: "यह परामर्श हटाया नहीं जा सका।",
    deleteTitle: "क्या यह परामर्श हटाना है?",
    deleteDescription: "{{title}} आपके हाल के इतिहास से स्थायी रूप से हट जाएगा।",
    cancel: "रद्द करें",
    delete: "हटाएं",
    loadingConversation: "बातचीत लोड हो रही है...",
    typing: "कृषि AI जवाब दे रहा है",
    conversationError: "यह बातचीत नहीं खुल सकी।",
    sendError: "संदेश नहीं भेजा जा सका। कनेक्शन जांचें और फिर कोशिश करें।",
    imageError: "फ़ोटो नहीं भेजी जा सकी। कनेक्शन जांचें और फिर कोशिश करें।",
    voiceUnavailable: "इस ब्राउज़र में आवाज़ से इनपुट उपलब्ध नहीं है।",
    voiceError: "आवाज़ इनपुट शुरू नहीं हो सका। माइक्रोफ़ोन अनुमति जांचें और फिर कोशिश करें।",
    stopVoice: "आवाज़ इनपुट रोकें",
    themeToggle: "थीम बदलें",
    openHistory: "बातचीत का इतिहास खोलें",
    deleteConversation: "परामर्श हटाएं",
  },
};

const SUGGESTIONS: Record<Lang, string[]> = {
  en: [
    "Who is your creator? 😎",
    "How can I control fungal growth in my field?",
    "Give me a quick irrigation plan for today.",
  ],
  hi: [
    "तुम्हारे निर्माता कौन है? 😎",
    "मेरे खेत में कवक वृद्धि को कैसे नियंत्रित करूं?",
    "आज के लिए एक त्वरित सिंचाई योजना दीजिए।",
  ],
};

const EMPTY_STATE_PROMPTS: Record<Lang, Array<{ label: string; prompt: string }>> = {
  en: [
    {
      label: "Crop disease",
      prompt: "My crop has a disease. Diagnose it and suggest treatment.",
    },
    {
      label: "Soil advice",
      prompt: "Give me soil health and fertilizer advice for my field.",
    },
    {
      label: "Weather plan",
      prompt: "Create a weather-based irrigation and farm plan for today.",
    },
  ],
  hi: [
    {
      label: "फसल रोग",
      prompt: "मेरी फसल में रोग है। इसका निदान करें और उपचार बताएं।",
    },
    {
      label: "मिट्टी सलाह",
      prompt: "मेरे खेत के लिए मिट्टी स्वास्थ्य और उर्वरक सलाह दें।",
    },
    {
      label: "मौसम योजना",
      prompt: "आज के लिए मौसम-आधारित सिंचाई और कृषि योजना बनाएं।",
    },
  ],
};

/* ─── Sub-components ─────────────────────────────────────── */

function TypingIndicator({ label }: { label: string }) {
  return (
    <div className="chat-message-row chat-message-row--assistant flex items-end gap-3 mb-4" role="status" aria-label={label}>
      <div
        className="chat-avatar chat-avatar--assistant w-8 h-8 rounded-full flex-shrink-0 flex items-center justify-center"
        style={{ background: "var(--accent)" }}
      >
        <Leaf size={14} color="#fff" />
      </div>
      <div
        className="px-4 py-3 rounded-2xl rounded-bl-sm"
        style={{ background: "var(--card)", border: "1px solid var(--border)" }}
      >
        <div className="flex gap-1 items-center h-4">
          {[0, 1, 2].map((i) => (
            <motion.div
              key={i}
              className="w-2 h-2 rounded-full"
              style={{ background: "var(--accent)" }}
              animate={{ y: [0, -5, 0] }}
              transition={{ duration: 0.6, repeat: Infinity, delay: i * 0.15 }}
            />
          ))}
        </div>
      </div>
    </div>
  );
}

function ImageBubble({ file }: { file: string }) {
  return (
    <div className="flex flex-col items-end gap-1 mb-1">
      <div
        className="rounded-2xl rounded-br-sm overflow-hidden"
        style={{
          border: "2px solid var(--accent)",
          maxWidth: "220px",
          background: "var(--muted)",
        }}
      >
        <div
          className="w-full flex items-center justify-center"
          style={{ height: "130px", background: "linear-gradient(135deg, #c8dfc4 0%, #e8f0e9 100%)" }}
        >
          <div className="flex flex-col items-center gap-2 opacity-60">
            <ImageIcon size={32} color="var(--primary)" />
            <span style={{ fontSize: "0.72rem", color: "var(--primary)", fontFamily: "'DM Mono', monospace" }}>
              PREVIEW
            </span>
          </div>
        </div>
        <div
          className="flex items-center gap-2 px-3 py-2"
          style={{ background: "rgba(45,106,47,0.08)", borderTop: "1px solid var(--border)" }}
        >
          <Paperclip size={11} color="var(--accent)" />
          <span
            style={{
              fontFamily: "'DM Mono', monospace",
              fontSize: "0.72rem",
              color: "var(--primary)",
              fontWeight: 500,
            }}
          >
            {file}
          </span>
        </div>
      </div>
    </div>
  );
}

function RecommendationCard({ rec, lang, labels }: { rec: Recommendation; lang: Lang; labels: Record<string, string> }) {
  return (
    <div
      className="rounded-2xl overflow-hidden shadow-md transition-colors"
      style={{
        background: "var(--card)",
        border: "1px solid var(--border)",
        maxWidth: "520px",
      }}
    >
      {/* Header */}
      <div
        className="px-5 py-3 flex items-center justify-between"
        style={{ background: "var(--primary)", borderBottom: "none" }}
      >
        <div className="flex items-center gap-2">
          <FlaskConical size={16} style={{ color: "var(--primary-foreground)" }} />
          <span
            style={{
              fontFamily: "'DM Mono', monospace",
              fontSize: "0.72rem",
              letterSpacing: "0.08em",
              color: "var(--primary-foreground)",
              textTransform: "uppercase",
              fontWeight: 700,
            }}
          >
            AI Field Report
          </span>
        </div>
        <div
          className="flex items-center gap-1.5 px-2.5 py-0.5 rounded-full"
          style={{ background: "rgba(0,0,0,0.15)", border: "1px solid rgba(255,255,255,0.25)" }}
        >
          <div className="w-1.5 h-1.5 rounded-full" style={{ background: "var(--primary-foreground)" }} />
          <span style={{ fontFamily: "'DM Mono', monospace", fontSize: "0.7rem", color: "var(--primary-foreground)", fontWeight: 600 }}>
            {rec.confidence}% {labels.confidence}
          </span>
        </div>
      </div>

      {/* Diagnosis */}
      <div className="px-5 py-4" style={{ borderBottom: "1px solid var(--border)" }}>
        <div className="flex items-center gap-2 mb-2">
          <CheckCircle2 size={14} style={{ color: "var(--accent)" }} />
          <span
            style={{
              fontFamily: "'DM Mono', monospace",
              fontSize: "0.7rem",
              letterSpacing: "0.08em",
              color: "var(--accent)",
              textTransform: "uppercase",
              fontWeight: 700,
            }}
          >
            {labels.diagnosis}
          </span>
        </div>
        <p style={{ color: "var(--foreground)", fontSize: "0.88rem", lineHeight: 1.65 }}>
          {lang === "hi" && rec.diagnosisHindi ? rec.diagnosisHindi : rec.diagnosis}
        </p>
      </div>

      {/* Treatment steps */}
      <div className="px-5 py-4" style={{ borderBottom: "1px solid var(--border)" }}>
        <div className="flex items-center gap-2 mb-3">
          <Sprout size={14} style={{ color: "var(--accent)" }} />
          <span
            style={{
              fontFamily: "'DM Mono', monospace",
              fontSize: "0.7rem",
              letterSpacing: "0.08em",
              color: "var(--accent)",
              textTransform: "uppercase",
              fontWeight: 700,
            }}
          >
            {labels.treatment}
          </span>
        </div>
        <div className="flex flex-col gap-3">
          {rec.treatment.map((t) => (
            <div key={t.step} className="flex gap-3">
              <div
                className="flex-shrink-0 w-6 h-6 rounded-full flex items-center justify-center mt-0.5"
                style={{ background: "var(--secondary)", border: "1px solid var(--border)" }}
              >
                <span
                  style={{
                    fontFamily: "'DM Mono', monospace",
                    fontSize: "0.65rem",
                    fontWeight: 700,
                    color: "var(--accent)",
                  }}
                >
                  {t.step}
                </span>
              </div>
              <div>
                <p style={{ fontWeight: 600, fontSize: "0.87rem", color: "var(--foreground)", marginBottom: "0.15rem" }}>
                  {lang === "hi" && t.actionHindi ? t.actionHindi : t.action}
                </p>
                <p style={{ fontSize: "0.82rem", color: "var(--muted-foreground)", lineHeight: 1.55 }}>
                  {lang === "hi" && t.detailHindi ? t.detailHindi : t.detail}
                </p>
              </div>
            </div>
          ))}
        </div>
      </div>

      {/* Dosage box */}
      <div className="px-5 py-4" style={{ borderBottom: "1px solid var(--border)" }}>
        <div className="flex items-center gap-2 mb-2">
          <FlaskConical size={14} style={{ color: "var(--accent)" }} />
          <span
            style={{
              fontFamily: "'DM Mono', monospace",
              fontSize: "0.7rem",
              letterSpacing: "0.08em",
              color: "var(--accent)",
              textTransform: "uppercase",
              fontWeight: 700,
            }}
          >
            {labels.dosage}
          </span>
        </div>
        <div
          className="px-4 py-3 rounded-xl"
          style={{
            background: "var(--secondary)",
            border: "1.5px solid var(--border)",
            fontFamily: "'DM Mono', monospace",
            fontSize: "0.82rem",
            color: "var(--foreground)",
            lineHeight: 1.6,
          }}
        >
          {lang === "hi" && rec.dosageHindi ? rec.dosageHindi : rec.dosage}
        </div>
      </div>

      {/* Warning */}
      <div className="px-5 py-4" style={{ borderBottom: "1px solid var(--border)" }}>
        <div
          className="flex gap-3 px-4 py-3 rounded-xl"
          style={{ background: "rgba(239, 68, 68, 0.1)", border: "1px solid rgba(239, 68, 68, 0.3)" }}
        >
          <AlertTriangle size={16} className="flex-shrink-0 mt-0.5 text-red-600 dark:text-red-400" />
          <div>
            <p
              className="text-red-600 dark:text-red-400"
              style={{
                fontFamily: "'DM Mono', monospace",
                fontSize: "0.68rem",
                letterSpacing: "0.08em",
                fontWeight: 700,
                textTransform: "uppercase",
                marginBottom: "0.25rem",
              }}
            >
              {labels.warning}
            </p>
            <p className="text-red-700 dark:text-red-300" style={{ fontSize: "0.82rem", lineHeight: 1.55 }}>
              {lang === "hi" && rec.warningHindi ? rec.warningHindi : rec.warning}
            </p>
          </div>
        </div>
      </div>

      {/* Follow-up */}
      <div className="px-5 py-4">
        <p
          style={{
            fontFamily: "'DM Mono', monospace",
            fontSize: "0.68rem",
            letterSpacing: "0.08em",
            color: "var(--muted-foreground)",
            textTransform: "uppercase",
            marginBottom: "0.4rem",
          }}
        >
          {labels.followUp}
        </p>
        <p style={{ fontSize: "0.85rem", color: "var(--foreground)", lineHeight: 1.6 }}>
          {lang === "hi" && rec.followUpHindi ? rec.followUpHindi : rec.followUp}
        </p>
      </div>
    </div>
  );
}

function MessageBubble({
  msg,
  lang,
  labels,
  userInitial,
}: {
  msg: ChatMessage;
  lang: Lang;
  labels: Record<string, string>;
  userInitial: string;
}) {
  const isUser = msg.role === "user";

  if (msg.type === "image" && isUser) {
    return (
      <motion.div
        initial={{ opacity: 0, y: 10 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.3 }}
        className="chat-message-row chat-message-row--user flex flex-col items-end mb-4"
      >
        <ImageBubble file={msg.imageFile!} />
        <span className="chat-message-meta" style={{ marginTop: "0.2rem" }}>
          {fmtTime(msg.timestamp)}
        </span>
      </motion.div>
    );
  }

  if (msg.type === "recommendation" && !isUser) {
    return (
      <motion.div
        initial={{ opacity: 0, y: 10 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.3 }}
        className="chat-message-row chat-message-row--assistant flex items-start gap-3 mb-4"
      >
        <div
          className="chat-avatar chat-avatar--assistant w-8 h-8 rounded-full flex-shrink-0 flex items-center justify-center mt-1"
          style={{ background: "var(--accent)" }}
        >
          <Leaf size={14} color="var(--accent-foreground)" />
        </div>
        <div className="chat-message-content flex flex-col gap-1">
          <span className="chat-message-meta">
            {labels.krishi} · {fmtTime(msg.timestamp)}
          </span>
          <RecommendationCard rec={msg.recommendation!} lang={lang} labels={labels} />
        </div>
      </motion.div>
    );
  }

  return (
    <motion.div
      initial={{ opacity: 0, y: 10 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.3 }}
      className={`chat-message-row ${isUser ? "chat-message-row--user flex-row-reverse" : "chat-message-row--assistant flex-row"} flex items-end gap-3 mb-4`}
    >
      <div
        className={`chat-avatar ${isUser ? "chat-avatar--user" : "chat-avatar--assistant"} w-8 h-8 rounded-full flex-shrink-0 flex items-center justify-center`}
        style={{
          background: isUser ? "var(--primary)" : "var(--accent)",
          color: isUser ? "var(--primary-foreground)" : "var(--accent-foreground)",
          flexShrink: 0,
        }}
      >
        {isUser ? (
          <span style={{ fontSize: "0.75rem", fontWeight: 700 }}>{userInitial}</span>
        ) : (
          <Leaf size={14} />
        )}
      </div>
      <div className={`chat-message-content flex flex-col ${isUser ? "items-end" : "items-start"} gap-1`}>
        <span className="chat-message-meta">
          {isUser ? labels.you : labels.krishi} · {fmtTime(msg.timestamp)}
        </span>
        <div
          className={`chat-bubble px-4 py-3 rounded-2xl shadow-sm ${isUser ? "chat-bubble--user" : "chat-bubble--assistant"}`}
          style={{
            background: isUser ? "var(--primary)" : "var(--chat-bubble-ai-bg)",
            color: isUser ? "var(--primary-foreground)" : "var(--chat-bubble-ai-text)",
            border: isUser ? "none" : "1px solid var(--border)",
            borderBottomRightRadius: isUser ? "4px" : undefined,
            borderBottomLeftRadius: !isUser ? "4px" : undefined,
            fontSize: "0.9rem",
            lineHeight: 1.65,
          }}
        >
          {isUser ? (
            lang === "hi" && msg.textHindi ? msg.textHindi : msg.text
          ) : (
            <div className="prose prose-sm dark:prose-invert max-w-none text-foreground dark:text-emerald-50">
              <ReactMarkdown remarkPlugins={[remarkGfm]}>
                {lang === "hi" && msg.textHindi ? msg.textHindi : msg.text}
              </ReactMarkdown>
            </div>
          )}
        </div>
      </div>
    </motion.div>
  );
}

/* ─── Main Component ─────────────────────────────────────── */
export default function ChatbotPage() {
  const navigate = useNavigate();
  const [lang, setLang] = useState<Lang>("en");
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [input, setInput] = useState("");
  const [typing, setTyping] = useState(false);
  const [conversations, setConversations] = useState<ConversationSummary[]>([]);
  const [activeConversationId, setActiveConversationId] = useState<number | null>(null);
  const [loadingConversations, setLoadingConversations] = useState(false);
  const [loadingMessages, setLoadingMessages] = useState(false);
  const [conversationError, setConversationError] = useState("");
  const [chatError, setChatError] = useState("");
  const [retryText, setRetryText] = useState<string | null>(null);
  const [conversationRetryId, setConversationRetryId] = useState<number | null>(null);
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [micActive, setMicActive] = useState(false);
  const [deleteTarget, setDeleteTarget] = useState<ConversationSummary | null>(null);
  const [deleteError, setDeleteError] = useState("");
  const [deletingConversation, setDeletingConversation] = useState(false);
  const { theme, toggleTheme } = useTheme();
  const { isAuthenticated, user, signOut } = useAuth();
  const bottomRef = useRef<HTMLDivElement>(null);
  const fileRef = useRef<HTMLInputElement>(null);
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const speechRecognitionRef = useRef<SpeechRecognitionLike | null>(null);
  const labels = LABELS[lang];
  const suggestions = SUGGESTIONS[lang];
  const emptyStatePrompts = EMPTY_STATE_PROMPTS[lang];
  const hasInput = input.trim().length > 0;
  const userInitial = user?.name.trim().charAt(0).toLocaleUpperCase() || "Y";

  useEffect(() => {
    const textarea = textareaRef.current;
    if (!textarea) return;

    textarea.style.height = "auto";
    textarea.style.height = `${Math.min(textarea.scrollHeight, 144)}px`;
  }, [input]);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, typing, chatError, loadingMessages]);

  useEffect(
    () => () => {
      speechRecognitionRef.current?.abort();
    },
    []
  );

  useEffect(() => {
    if (isAuthenticated) {
      loadConversations();
    } else {
      setConversations([]);
      setMessages([]);
      setActiveConversationId(null);
    }
  }, [isAuthenticated]);

  async function loadConversations(selectId?: number) {
    setLoadingConversations(true);
    setConversationError("");
    try {
      const list = await fetchConversations();
      setConversations(list);
      if (selectId) {
        selectConversation(selectId);
      }
    } catch (err) {
      console.error("Failed to load conversations:", err);
      setConversationError(labels.historyError);
    } finally {
      setLoadingConversations(false);
    }
  }

  async function selectConversation(id: number) {
    setActiveConversationId(id);
    setSidebarOpen(false);
    setLoadingMessages(true);
    setChatError("");
    setRetryText(null);
    setConversationRetryId(id);
    setMessages([]);
    try {
      const detail = await fetchConversationMessages(id);
      setMessages(detail.messages || []);
      setConversationRetryId(null);
    } catch (err) {
      console.error("Failed to load conversation messages:", err);
      setChatError(labels.conversationError);
    } finally {
      setLoadingMessages(false);
    }
  }

  function startNewConsult() {
    setActiveConversationId(null);
    setMessages([]);
    setInput("");
    setChatError("");
    setRetryText(null);
    setConversationRetryId(null);
    if (textareaRef.current) {
      textareaRef.current.style.height = "auto";
    }
    setSidebarOpen(false);
  }

  function handleDeleteConversation(id: number) {
    const target = conversations.find((conversation) => conversation.id === id);
    if (!target) return;

    setDeleteError("");
    setDeleteTarget(target);
  }

  async function confirmDeleteConversation(event: React.MouseEvent<HTMLButtonElement>) {
    event.preventDefault();
    if (!deleteTarget) return;

    setDeletingConversation(true);
    setDeleteError("");
    try {
      await deleteConversation(deleteTarget.id);
      setConversations((prev) => prev.filter((c) => c.id !== deleteTarget.id));
      if (activeConversationId === deleteTarget.id) {
        startNewConsult();
      }
      setDeleteTarget(null);
    } catch (err) {
      console.error("Failed to delete conversation:", err);
      setDeleteError(labels.deleteError);
    } finally {
      setDeletingConversation(false);
    }
  }

  async function sendMessage(messageOverride?: string, isRetry = false) {
    const trimmed = (messageOverride ?? input).trim();
    if (!trimmed || typing) return;

    const now = new Date().toLocaleTimeString("en-IN", {
      hour: "2-digit",
      minute: "2-digit",
    });

    const userMsg: ChatMessage = {
      id: `m${Date.now()}`,
      role: "user",
      type: "text",
      text: trimmed,
      timestamp: now,
    };

    if (!isRetry) {
      setMessages((prev) => [...prev, userMsg]);
      setRetryText(null);
      setInput("");
    }
    setChatError("");
    setConversationRetryId(null);
    if (!isRetry && textareaRef.current) {
      textareaRef.current.style.height = "auto";
    }
    setTyping(true);

    try {
      const response = await sendChatMessage({
        message: trimmed,
        conversation_id: activeConversationId,
      });

      if (response.conversation_id) {
        setActiveConversationId(response.conversation_id);
      }

      loadConversations();

      if (response.messages && response.messages.length > 0) {
        setMessages(response.messages);
      } else if (response.reply) {
        const aiMsg: ChatMessage = {
          id: `m${Date.now()}-ai`,
          role: "ai",
          type: "text",
          text: response.reply,
          timestamp: new Date().toLocaleTimeString("en-IN", {
            hour: "2-digit",
            minute: "2-digit",
          }),
        };
        setMessages((prev) => [...prev, aiMsg]);
      }
      setRetryText(null);
    } catch (error) {
      console.error("Chat Error:", error);
      setChatError(labels.sendError);
      setRetryText(trimmed);
    } finally {
      setTyping(false);
    }
  }

  function toggleVoiceInput() {
    if (speechRecognitionRef.current) {
      speechRecognitionRef.current.stop();
      return;
    }

    const Recognition = window.SpeechRecognition ?? window.webkitSpeechRecognition;
    if (!Recognition) {
      setChatError(labels.voiceUnavailable);
      return;
    }

    setChatError("");
    const recognition = new Recognition();
    recognition.lang = lang === "hi" ? "hi-IN" : "en-IN";
    recognition.continuous = false;
    recognition.interimResults = false;
    recognition.onresult = (event) => {
      let transcript = "";
      for (let index = event.resultIndex; index < event.results.length; index += 1) {
        transcript += event.results[index]?.[0]?.transcript ?? "";
      }

      const recognizedText = transcript.trim();
      if (recognizedText) {
        setInput((current) => `${current.trimEnd()}${current.trim() ? " " : ""}${recognizedText}`);
        textareaRef.current?.focus();
      }
    };
    recognition.onerror = (event) => {
      console.error("Voice input error:", event.error);
      setChatError(labels.voiceError);
      setMicActive(false);
    };
    recognition.onend = () => {
      setMicActive(false);
      if (speechRecognitionRef.current === recognition) {
        speechRecognitionRef.current = null;
      }
    };

    speechRecognitionRef.current = recognition;
    try {
      recognition.start();
      setMicActive(true);
    } catch (error) {
      console.error("Failed to start voice input:", error);
      speechRecognitionRef.current = null;
      setMicActive(false);
      setChatError(labels.voiceError);
    }
  }

  function handleKeyDown(e: React.KeyboardEvent) {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      sendMessage();
    }
  }

  function handleSuggestionClick(text: string) {
    setInput(text);
    textareaRef.current?.focus();
  }

  function handleEmptyStatePrompt(prompt: string) {
    setInput(prompt);
    textareaRef.current?.focus();
  }

  function handleGoHome() {
    setSidebarOpen(false);
    navigate("/");
  }

  function handleExportAdvice() {
    const sections = messages.map((message, index) => {
      const speaker = message.role === "ai" ? labels.krishi : labels.you;
      const body =
        message.type === "recommendation" && message.recommendation
          ? [
            `${labels.diagnosis}: ${lang === "hi" && message.recommendation.diagnosisHindi ? message.recommendation.diagnosisHindi : message.recommendation.diagnosis}`,
            `${labels.treatment}: ${message.recommendation.treatment
              .map((step) => `${step.step}. ${lang === "hi" && step.actionHindi ? step.actionHindi : step.action}`)
              .join("; ")}`,
          ].join("\n")
          : lang === "hi" && message.textHindi
            ? message.textHindi
            : message.text || "";

      return [
        `${index + 1}. ${speaker} | ${fmtTime(message.timestamp)}`,
        body,
      ].join("\n");
    });

    const content = [
      `Krishi Saarthi ${labels.export}`,
      `Generated: ${new Date().toLocaleString("en-IN")}`,
      "",
      ...(sections.length > 0 ? sections : ["No consultation messages available."]),
    ].join("\n");

    const blob = new Blob([content], { type: "text/plain;charset=utf-8" });
    const url = window.URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `krishi-saarthi-advice-${new Date().toISOString().slice(0, 10)}.txt`;
    link.click();
    window.URL.revokeObjectURL(url);
  }

  function handleToggleLanguage(nextLang: Lang) {
    setLang(nextLang);
  }

  function handleLogout() {
    setSidebarOpen(false);
    signOut();
  }


  return (
    <div
      className="krishi-chat-shell flex h-screen overflow-hidden transition-colors"
      style={{
        fontFamily: "'Inter', sans-serif",
      }}
    >
      {/* ── Sidebar overlay on mobile ── */}
      <AnimatePresence>
        {sidebarOpen && (
          <motion.div
            className="fixed inset-0 z-30 md:hidden"
            style={{ background: "rgba(26,28,20,0.5)" }}
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            onClick={() => setSidebarOpen(false)}
          />
        )}
      </AnimatePresence>

      {/* ── Left Sidebar ── */}
      <aside
        className={`
          chat-sidebar
          fixed md:relative z-40 md:z-auto
          h-full flex flex-col
          transition-transform duration-300
          ${sidebarOpen ? "translate-x-0" : "-translate-x-full md:translate-x-0"}
        `}
        style={{
          width: "280px",
          minWidth: "280px",
        }}
      >
        {/* Logo */}
        <div
          className="flex items-center gap-2.5 px-5 py-5"
          style={{ borderBottom: "1px solid rgba(255,255,255,0.07)" }}
        >
          <div
            onClick={() => navigate("/")}
            className="flex items-center gap-2.5 cursor-pointer transition-opacity hover:opacity-80"
          >
            <div
              className="w-8 h-8 rounded-full flex items-center justify-center flex-shrink-0"
              style={{ background: "var(--accent)" }}
            >
              <Leaf size={15} color="#fff" />
            </div>
            <span
              style={{
                fontFamily: "'Playfair Display', serif",
                fontWeight: 600,
                fontSize: "1rem",
                color: "#fff",
              }}
            >
              Krishi Saarthi
            </span>
          </div>
          <button
            className="ml-auto md:hidden"
            onClick={() => setSidebarOpen(false)}
            style={{ color: "rgba(255,255,255,0.4)" }}
          >
            <X size={18} />
          </button>
        </div>

        {/* New consultation */}
        <div className="px-4 pt-5 pb-3">
          <button
            onClick={startNewConsult}
            className="chat-new-button w-full flex items-center justify-center gap-2 rounded-xl px-4 py-2.5 text-sm font-medium transition-opacity hover:opacity-90 active:scale-[0.98]"
            style={{
              background: "var(--accent)",
              color: "#fff",
            }}
          >
            <Plus size={16} />
            {labels.newConsult}
          </button>
        </div>

        {/* Recent history */}
        <div className="px-4 flex-1 overflow-y-auto" style={{ scrollbarWidth: "none" }}>
          <p
            className="mb-3"
            style={{
              fontFamily: "'DM Mono', monospace",
              fontSize: "0.75rem",
              letterSpacing: "0.1em",
              color: "rgba(255,255,255,0.35)",
              textTransform: "uppercase",
            }}
          >
            {labels.recentHistory}
          </p>
          <div className="flex flex-col gap-1">
            {conversationError ? (
              <div className="rounded-xl border border-white/10 bg-white/5 px-3 py-3 text-sm text-white/70" role="alert">
                <p>{conversationError}</p>
                <button
                  type="button"
                  onClick={() => loadConversations()}
                  className="mt-2 text-xs font-semibold text-[var(--accent)] hover:underline"
                >
                  {labels.retry}
                </button>
              </div>
            ) : loadingConversations && conversations.length === 0 ? (
              <div className="flex items-center justify-center gap-2 px-3 py-4 text-xs text-white/45" role="status">
                <Loader2 size={14} className="animate-spin" />
                {labels.loadingHistory}
              </div>
            ) : conversations.length === 0 ? (
              <div
                className="px-3 py-4 text-center"
                style={{
                  fontSize: "0.75rem",
                  color: "rgba(255,255,255,0.3)",
                  fontFamily: "'DM Mono', monospace",
                }}
              >
                {labels.noHistory}
              </div>
            ) : (
              conversations.map((c) => (
                <div
                  key={c.id}
                  className="chat-history-item group relative w-full flex items-center gap-2 rounded-xl transition-colors hover:bg-white/5"
                  data-active={activeConversationId === c.id}
                  style={{
                    background:
                      activeConversationId === c.id
                        ? "rgba(122,182,72,0.15)"
                        : "transparent",
                    border:
                      activeConversationId === c.id
                        ? "1px solid rgba(122,182,72,0.25)"
                        : "1px solid transparent",
                  }}
                >
                  <button
                    type="button"
                    onClick={() => selectConversation(c.id)}
                    className="flex min-w-0 flex-1 items-center gap-2.5 px-3 py-2.5 text-left"
                    aria-pressed={activeConversationId === c.id}
                  >
                    <div
                      className="w-7 h-7 rounded-lg flex items-center justify-center flex-shrink-0"
                      style={{
                        background:
                          activeConversationId === c.id
                            ? "rgba(122,182,72,0.2)"
                            : "rgba(255,255,255,0.06)",
                      }}
                    >
                      <MessageSquare
                        size={13}
                        color={activeConversationId === c.id ? "var(--accent)" : "rgba(255,255,255,0.4)"}
                      />
                    </div>
                    <div className="min-w-0 flex-1 pr-8">
                      <p
                        className="truncate"
                        style={{
                          fontSize: "0.85rem",
                          fontWeight: 500,
                          color: activeConversationId === c.id ? "#fff" : "rgba(255,255,255,0.65)",
                        }}
                      >
                        {c.title}
                      </p>
                      <p
                        style={{
                          fontSize: "0.72rem",
                          color: "rgba(255,255,255,0.3)",
                          fontFamily: "'DM Mono', monospace",
                        }}
                      >
                        <Clock size={9} className="inline mr-1" />
                        {formatSublabel(c.updated_at)}
                      </p>
                    </div>
                  </button>

                  <button
                    onClick={() => handleDeleteConversation(c.id)}
                    className="absolute right-2 flex h-10 w-10 items-center justify-center rounded-lg text-white/40 transition-colors hover:bg-white/10 hover:text-white"
                    title={labels.deleteConversation}
                    aria-label={labels.deleteConversation}
                  >
                    <Trash2 size={15} />
                  </button>
                </div>
              ))
            )}
          </div>
        </div>

        {/* Bottom controls */}
        <div
          className="px-4 py-4 flex flex-col gap-2"
          style={{ borderTop: "1px solid rgba(255,255,255,0.07)" }}
        >
          {user && (
            <div className="chat-profile">
              <div className="chat-profile__avatar" aria-hidden="true">{userInitial}</div>
              <div className="min-w-0">
                <p className="chat-profile__name truncate">{user.name}</p>
                <p className="chat-profile__email truncate">{user.email}</p>
              </div>
            </div>
          )}
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <button
                className="w-full flex items-center gap-3 px-3 py-2.5 rounded-xl transition-colors hover:bg-white/5"
                style={{ color: "rgba(255,255,255,0.6)", fontSize: "0.87rem" }}
              >
                <Settings size={16} color="rgba(255,255,255,0.35)" />
                <span>{labels.settings}</span>
              </button>
            </DropdownMenuTrigger>
            <DropdownMenuContent
              side="top"
              align="start"
              sideOffset={10}
              collisionPadding={12}
              className="w-[min(18rem,calc(100vw-2rem))] max-h-[calc(100vh-6rem)] overflow-y-auto rounded-2xl border border-white/10 bg-[#23261d] p-2 shadow-2xl"
            >
              <DropdownMenuItem
                onSelect={handleGoHome}
                className="min-h-11 gap-3 rounded-xl px-3 py-3 text-sm text-white/80 focus:bg-white/5 focus:text-white"
              >
                <Home size={16} color="var(--accent)" />
                <span>{lang === "en" ? "Home" : "मुख्य पृष्ठ"}</span>
              </DropdownMenuItem>
              <DropdownMenuItem
                onSelect={handleExportAdvice}
                className="min-h-11 gap-3 rounded-xl px-3 py-3 text-sm text-white/80 focus:bg-white/5 focus:text-white"
              >
                <Download size={16} color="var(--accent)" />
                <span>{labels.export}</span>
              </DropdownMenuItem>
              <DropdownMenuItem
                onSelect={handleLogout}
                className="min-h-11 gap-3 rounded-xl px-3 py-3 text-sm text-white/80 focus:bg-white/5 focus:text-white"
              >
                <LogOut size={16} color="var(--accent)" />
                <span>{labels.logout}</span>
              </DropdownMenuItem>
              <DropdownMenuSeparator className="my-2 bg-white/10" />
              <DropdownMenuLabel className="px-3 pb-2 pt-1 text-xs uppercase tracking-[0.14em] text-white/35">
                {lang === "en" ? "Language" : "भाषा"}
              </DropdownMenuLabel>
              <DropdownMenuRadioGroup value={lang} onValueChange={(value) => handleToggleLanguage(value as Lang)}>
                <DropdownMenuRadioItem
                  value="en"
                  className="min-h-11 rounded-xl px-3 py-3 text-sm text-white/80 focus:bg-white/5 focus:text-white"
                >
                  <Languages size={16} color="var(--accent)" />
                  <span>English</span>
                </DropdownMenuRadioItem>
                <DropdownMenuRadioItem
                  value="hi"
                  className="min-h-11 rounded-xl px-3 py-3 text-sm text-white/80 focus:bg-white/5 focus:text-white"
                >
                  <Languages size={16} color="var(--accent)" />
                  <span>हिन्दी</span>
                </DropdownMenuRadioItem>
              </DropdownMenuRadioGroup>
            </DropdownMenuContent>
          </DropdownMenu>
        </div>
      </aside>

      {/* ── Main chat area ── */}
      <div className="flex-1 flex flex-col min-w-0 h-full">

        {/* Chat header */}
        <header
          className="chat-header flex items-center gap-4 px-5 py-3.5 flex-shrink-0"
          style={{
            borderBottom: "1px solid var(--border)",
          }}
        >
          <div className="flex items-center gap-3">
            {/* Mobile toggle */}
            <button
              className="md:hidden"
              onClick={() => setSidebarOpen(true)}
              style={{ color: "var(--foreground)" }}
              aria-label={labels.openHistory}
            >
              <Menu size={20} />
            </button>

            <div
              className="chat-header__icon w-9 h-9 rounded-full flex items-center justify-center"
              style={{ background: "var(--accent)", color: "var(--accent-foreground)" }}
            >
              <Leaf size={16} />
            </div>
            <div>
              <div className="flex items-center gap-2">
                <p className="chat-header__title">{labels.krishi}</p>
                <span className="chat-presence">
                  <span className="chat-presence__dot" />
                  {labels.online}
                </span>
              </div>
              <p className="chat-header__subtitle">
                {lang === "en" ? "Powered by LLM · Agronomic AI" : "LLM द्वारा संचालित · कृषि AI"}
              </p>
            </div>
          </div>

          <div className="ml-auto flex items-center gap-2">
            <button
              onClick={toggleTheme}
              className="flex items-center justify-center p-2 rounded-xl transition-colors hover:bg-[var(--secondary)] text-[var(--primary)]"
              style={{
                border: "1px solid var(--border)",
              }}
              aria-label={labels.themeToggle}
            >
              {theme === "dark" ? <Sun size={17} /> : <Moon size={17} />}
            </button>
          </div>
        </header>

        {/* Message stream */}
        <div
          className="chat-stream flex-1 overflow-y-auto px-5 md:px-8 py-6"
          style={{ scrollbarWidth: "thin", scrollbarColor: "var(--border) transparent" }}
        >
          <div className="chat-stream__inner max-w-3xl mx-auto h-full">
            {loadingMessages ? (
              <div className="chat-loading-state" role="status">
                <Loader2 size={18} className="animate-spin" />
                {labels.loadingConversation}
              </div>
            ) : messages.length === 0 && !typing && !chatError ? (
              <div className="flex h-full min-h-[420px] items-center justify-center">
                <div
                  className="chat-empty-card w-full max-w-xl rounded-[28px] border p-8 text-center shadow-lg transition-colors"
                  style={{
                    background: "var(--chat-empty-card-bg)",
                    borderColor: "var(--border)",
                  }}
                >
                  <div
                    className="chat-empty-card__icon mx-auto mb-4 flex h-14 w-14 items-center justify-center rounded-full shadow-md"
                    style={{ color: "var(--primary-foreground)" }}
                  >
                    <Leaf size={24} />
                  </div>
                  <h3 className="chat-empty-card__title">
                    {lang === "en" ? "How can Krishi AI help you today?" : "आज कृषि AI आपकी किस तरह मदद कर सकता है?"}
                  </h3>
                  <p className="chat-empty-card__description">
                    {lang === "en"
                      ? "Ask about crops, soil, pests, irrigation, or upload a photo for quick guidance."
                      : "फसल, मिट्टी, कीट, सिंचाई के बारे में पूछें या त्वरित मार्गदर्शन के लिए फोटो अपलोड करें।"}
                  </p>
                  <div className="mt-6 flex flex-wrap justify-center gap-2">
                    {emptyStatePrompts.map((chip) => (
                      <button
                        key={chip.label}
                        onClick={() => handleEmptyStatePrompt(chip.prompt)}
                        className="chat-prompt-chip rounded-full px-3 py-1.5 text-sm transition-colors"
                        style={{
                          background: "var(--secondary)",
                          color: "var(--accent)",
                          border: "1px solid var(--border)",
                        }}
                      >
                        {chip.label}
                      </button>
                    ))}
                  </div>
                </div>
              </div>
            ) : (
              <>
                {messages.map((msg) => (
                  <MessageBubble key={msg.id} msg={msg} lang={lang} labels={labels} userInitial={userInitial} />
                ))}
                {chatError && (
                  <div className="chat-error-state" role="alert" aria-live="assertive">
                    <AlertTriangle size={17} className="shrink-0" />
                    <p className="flex-1">{chatError}</p>
                    {(retryText || conversationRetryId !== null) && (
                      <button
                        type="button"
                        onClick={() =>
                          conversationRetryId !== null
                            ? selectConversation(conversationRetryId)
                            : retryText && sendMessage(retryText, true)
                        }
                        disabled={typing}
                        className="chat-error-state__retry"
                      >
                        {labels.retry}
                      </button>
                    )}
                  </div>
                )}
                {typing && <TypingIndicator label={labels.typing} />}
              </>
            )}
            <div ref={bottomRef} />
          </div>
        </div>

        {/* Input bar */}
        <div
          className="chat-composer-area flex-shrink-0 px-5 md:px-8 py-4 transition-colors"
          style={{
            borderTop: "1px solid var(--border)",
          }}
        >
          <div className="max-w-3xl mx-auto">
            <div className="mb-3 flex flex-wrap gap-2">
              {messages.length === 0 && !typing && suggestions.map((suggestion) => (
                <button
                  key={suggestion}
                  onClick={() => sendMessage(suggestion)}
                  className="chat-suggestion rounded-full border px-3 py-2 text-left text-sm transition-all hover:-translate-y-0.5"
                  style={{
                    background: "var(--chat-suggestion-bg)",
                    borderColor: "var(--chat-suggestion-border)",
                    color: "var(--foreground)",
                  }}
                >
                  {suggestion}
                </button>
              ))}
            </div>

            <div
              className="chat-composer flex items-end gap-2 px-4 py-3 rounded-2xl transition-shadow shadow-sm focus-within:ring-1 focus-within:ring-[var(--accent)]"
              style={{
                background: "var(--card)",
                border: "1.5px solid var(--border)",
              }}
            >
              {/* Attach */}
              <input
                ref={fileRef}
                type="file"
                accept="image/*"
                className="hidden"
                disabled={typing}
                onChange={async (e) => {
                  const file = e.target.files?.[0];
                  if (!file) return;
                  const fileName = file.name;
                  e.target.value = "";
                  setChatError("");
                  setRetryText(null);
                  setConversationRetryId(null);

                  const now = new Date().toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit" });
                  setMessages((prev) => [
                    ...prev,
                    { id: `img-${Date.now()}`, role: "user", type: "image", imageFile: fileName, timestamp: now },
                  ]);
                  setTyping(true);

                  try {
                    const response = await sendChatMessage({
                      message: `[Field Image: ${fileName}] Please inspect this image and advise.`,
                      conversation_id: activeConversationId,
                      image_file: fileName,
                    });
                    if (response.conversation_id) {
                      setActiveConversationId(response.conversation_id);
                    }
                    loadConversations();
                    if (response.messages && response.messages.length > 0) {
                      setMessages(response.messages);
                    }
                  } catch (err) {
                    console.error("Image upload send error:", err);
                    setChatError(labels.imageError);
                  } finally {
                    setTyping(false);
                  }
                }}
              />
              <button
                onClick={() => fileRef.current?.click()}
                disabled={typing}
                className="chat-composer__action flex-shrink-0 self-end w-10 h-10 rounded-lg flex items-center justify-center transition-colors hover:bg-[var(--secondary)]"
                title={labels.attach}
                style={{ color: "var(--muted-foreground)" }}
              >
                <Paperclip size={17} />
              </button>

              {/* Text input */}
              <textarea
                ref={textareaRef}
                rows={1}
                value={input}
                onChange={(e) => {
                  setInput(e.target.value);
                }}
                onKeyDown={handleKeyDown}
                placeholder={labels.placeholder}
                aria-label={labels.placeholder}
                className="flex-1 resize-none outline-none bg-transparent"
                style={{
                  color: "var(--foreground)",
                  fontSize: "0.9rem",
                  lineHeight: 1.55,
                  minHeight: "44px",
                  maxHeight: "144px",
                  overflowY: "auto",
                  scrollbarWidth: "none",
                  paddingTop: "2px",
                }}
              />

              {/* Mic */}
              <button
                onClick={toggleVoiceInput}
                disabled={typing}
                className="chat-composer__action flex-shrink-0 self-end w-10 h-10 rounded-lg flex items-center justify-center transition-colors"
                title={micActive ? labels.stopVoice : labels.voice}
                aria-label={micActive ? labels.stopVoice : labels.voice}
                aria-pressed={micActive}
                style={{
                  color: micActive ? "#fff" : "var(--muted-foreground)",
                  background: micActive ? "var(--accent)" : "transparent",
                }}
              >
                {micActive ? <MicOff size={17} /> : <Mic size={17} />}
              </button>

              {/* Send */}
              <button
                onClick={() => sendMessage()}
                disabled={!hasInput || typing}
                className="chat-composer__send flex-shrink-0 self-end w-10 h-10 rounded-lg flex items-center justify-center transition-all enabled:hover:opacity-90 enabled:shadow-sm disabled:opacity-35 disabled:cursor-not-allowed"
                aria-label={lang === "en" ? "Send message" : "संदेश भेजें"}
                style={{
                  background: hasInput ? "var(--accent)" : "var(--muted)",
                  color: hasInput ? "#fff" : "var(--muted-foreground)",
                }}
              >
                <Send size={17} />
              </button>
            </div>

            <p
              className="mt-2 text-center"
              style={{
                fontFamily: "'DM Mono', monospace",
                fontSize: "0.67rem",
                color: "var(--muted-foreground)",
                letterSpacing: "0.02em",
              }}
            >
              {lang === "en"
                ? "Krishi AI may make mistakes. Verify critical advice with a certified agronomist."
                : "कृषि AI गलतियाँ कर सकता है। महत्वपूर्ण सलाह को प्रमाणित कृषि विशेषज्ञ से सत्यापित करें।"}
            </p>
          </div>
        </div>
      </div>

      <AlertDialog
        open={Boolean(deleteTarget)}
        onOpenChange={(open) => {
          if (!open && !deletingConversation) {
            setDeleteTarget(null);
            setDeleteError("");
          }
        }}
      >
        <AlertDialogContent className="border border-border bg-[var(--card)] text-[var(--foreground)] sm:max-w-[28rem]">
          <AlertDialogHeader>
            <AlertDialogTitle>{labels.deleteTitle}</AlertDialogTitle>
            <AlertDialogDescription>
              {labels.deleteDescription.replace("{{title}}", deleteTarget?.title ?? labels.noHistory)}
            </AlertDialogDescription>
          </AlertDialogHeader>
          {deleteError && (
            <p className="text-sm text-destructive" role="alert" aria-live="assertive">
              {deleteError}
            </p>
          )}
          <AlertDialogFooter>
            <AlertDialogCancel disabled={deletingConversation}>{labels.cancel}</AlertDialogCancel>
            <AlertDialogAction
              onClick={confirmDeleteConversation}
              disabled={deletingConversation}
              className="bg-red-600 text-white hover:bg-red-700"
            >
              {deletingConversation ? <Loader2 className="size-4 animate-spin" /> : labels.delete}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
}