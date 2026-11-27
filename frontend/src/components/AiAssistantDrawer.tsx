import { useEffect, useRef, useState } from 'react';
import { Loader2, MessageSquareText, Send, X } from 'lucide-react';
import { ApiError, sendAiChatMessage } from '../api/client';
import type { AiAskRequest } from './ai/AiContext';
import { cleanDisplayText, formatRuProse } from '../lib/format';
import { humanizeCodes } from '../lib/labels';
import { Markdown } from './ai/Markdown';

interface ChatMessage {
  id: string;
  sender: 'user' | 'assistant';
  text: string;
  provider?: string;
}

interface AiAssistantDrawerProps {
  isOpen: boolean;
  onClose: () => void;
  selectedOfficeId?: number;
  selectedRegionId?: number;
  /** Вопрос, заданный из другого экрана («Спросить ИИ»). */
  request?: AiAskRequest | null;
}

const DEFAULT_SUGGESTIONS = [
  'Какие ОПС дают наибольший перерасход тепла и электроэнергии?',
  'Где установка погодозависимой автоматики (ПЗА) окупится быстрее чем за 12 месяцев?',
  'Есть ли риски по линии СБ или ИТ (ночное потребление)?',
];

const OFFICE_OPEN_SUGGESTIONS = [
  'Проанализируй текущее отделение: где перерасход и какие меры нужны?',
  'Сравни текущее отделение с когортой близнецов по погоде (ГСОП)',
  'Какие меры экономии окупятся здесь быстрее чем за 12 месяцев?',
];

const PROVIDER_LABELS: Record<string, string> = {
  local_analytics_fallback: 'локальная аналитика по данным системы, без внешней модели',
  local_fallback: 'локальная аналитика по данным системы, без внешней модели',
  gigachat: 'GigaChat',
  ollama: 'локальная модель (Ollama)',
  deepseek: 'DeepSeek',
  openai_compatible: 'внешняя модель',
};

export function AiAssistantDrawer({
  isOpen,
  onClose,
  selectedOfficeId,
  selectedRegionId,
  request,
}: AiAssistantDrawerProps) {
  const [messages, setMessages] = useState<ChatMessage[]>([
    {
      id: 'welcome',
      sender: 'assistant',
      text: 'Здравствуйте! Я помощник энергоменеджера. Отвечаю по фактическим показаниям, паспортам отделений и найденным аномалиям: спросите о перерасходе, мерах экономии или конкретном ОПС.',
    },
  ]);
  const [input, setInput] = useState('');
  const [suggestions, setSuggestions] = useState<string[]>(
    selectedOfficeId ? OFFICE_OPEN_SUGGESTIONS : DEFAULT_SUGGESTIONS,
  );
  const [loading, setLoading] = useState(false);
  const endRef = useRef<HTMLDivElement | null>(null);
  const handledRequest = useRef<number | null>(null);
  const prevOfficeRef = useRef<number | undefined>(selectedOfficeId);

  useEffect(() => {
    if (prevOfficeRef.current !== selectedOfficeId) {
      prevOfficeRef.current = selectedOfficeId;
      setSuggestions(selectedOfficeId ? OFFICE_OPEN_SUGGESTIONS : DEFAULT_SUGGESTIONS);
    }
  }, [selectedOfficeId]);

  const send = async (text: string, officeId: number | undefined) => {
    setMessages((prev) => [...prev, { id: `u-${Date.now()}`, sender: 'user', text }]);
    setLoading(true);
    try {
      const res = await sendAiChatMessage({
        message: text,
        office_id: officeId,
        region_id: selectedRegionId,
      });
      setMessages((prev) => [
        ...prev,
        { id: `a-${Date.now()}`, sender: 'assistant', text: res.reply, provider: res.provider },
      ]);
      if (res.suggested_questions?.length) {
        setSuggestions(res.suggested_questions);
      }
    } catch (err) {
      const reason = err instanceof Error ? err.message : 'Не удалось получить ответ.';
      // 429 — лимит запросов: сообщение сервера уже объясняет, когда повторить
      const limited = err instanceof ApiError && err.status === 429;
      setMessages((prev) => [
        ...prev,
        {
          id: `e-${Date.now()}`,
          sender: 'assistant',
          text: limited ? reason : `Помощник сейчас недоступен: ${reason}`,
        },
      ]);
    } finally {
      setLoading(false);
    }
  };

  const handleSend = (promptText?: string) => {
    const text = (promptText ?? input).trim();
    if (!text || loading) {
      return;
    }
    if (!promptText) {
      setInput('');
    }
    void send(text, selectedOfficeId);
  };

  // Вопрос с другого экрана отправляется один раз
  useEffect(() => {
    if (!request || handledRequest.current === request.id) {
      return;
    }
    handledRequest.current = request.id;
    void send(request.question, request.officeId);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [request]);

  useEffect(() => {
    // Прокручиваем к началу последнего ответа, чтобы его читали сверху
    endRef.current?.scrollIntoView({ block: 'start', behavior: 'smooth' });
  }, [messages.length, isOpen]);

  useEffect(() => {
    if (!isOpen) {
      return;
    }
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        onClose();
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [isOpen, onClose]);

  if (!isOpen) {
    return null;
  }

  return (
    <div
      className="fixed inset-0 z-50 flex justify-end bg-slate-900/40 backdrop-blur-[1px]"
      onMouseDown={onClose}
    >
      <aside
        role="dialog"
        aria-label="ИИ-помощник энергоменеджера"
        onMouseDown={(event) => event.stopPropagation()}
        className="flex h-full w-full max-w-lg flex-col bg-white shadow-2xl"
      >
        <div className="flex items-center justify-between border-b border-post-border bg-white px-5 py-4 text-post-black">
          <div className="flex items-center gap-3">
            <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-post-light text-post-blue">
              <MessageSquareText className="h-5 w-5" />
            </div>
            <div>
              <h2 className="text-sm font-bold text-post-black">Аналитический помощник</h2>
              <p className="text-xs text-post-metal">Расчёты по показаниям и паспортам ОПС</p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1.5 text-post-metal transition hover:bg-post-surface hover:text-post-black"
            aria-label="Закрыть панель ИИ-помощника"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        <div className="flex-1 space-y-3 overflow-y-auto bg-post-canvas p-4">
          {messages.map((msg, index) => (
            <div
              key={msg.id}
              ref={index === messages.length - 1 ? endRef : undefined}
              className={`flex flex-col ${msg.sender === 'user' ? 'items-end' : 'items-start'}`}
            >
              <div
                className={`rounded-2xl px-3.5 py-2.5 text-sm leading-relaxed shadow-sm ${
                  msg.sender === 'user'
                    ? 'max-w-[88%] bg-post-blue text-white'
                    : 'max-w-full border border-slate-200 bg-white text-slate-800'
                }`}
              >
                {msg.sender === 'assistant' ? (
                  <Markdown source={formatRuProse(cleanDisplayText(humanizeCodes(msg.text)))} />
                ) : (
                  <p className="whitespace-pre-line">{msg.text}</p>
                )}
                {msg.provider && (
                  <span className="mt-2 inline-block rounded bg-slate-100 px-1.5 py-0.5 text-[10px] font-medium text-slate-500">
                    Источник: {PROVIDER_LABELS[msg.provider] ?? msg.provider}
                  </span>
                )}
              </div>
            </div>
          ))}

          {loading && (
            <div className="flex items-center gap-2 text-xs text-slate-500">
              <Loader2 className="h-4 w-4 animate-spin text-post-blue" />
              Анализирую показатели ОПС...
            </div>
          )}
        </div>

        <div className="border-t border-post-border bg-post-surface/70 px-4 py-2.5">
          <div className="mb-1.5 text-[11px] font-medium text-post-metal">
            Частые запросы:
          </div>
          <div className="flex flex-wrap gap-1.5">
            {suggestions.slice(0, 3).map((q) => (
              <button
                key={q}
                type="button"
                onClick={() => handleSend(q)}
                disabled={loading}
                className="rounded-lg border border-post-border bg-white px-2.5 py-1 text-left text-xs leading-snug text-post-black transition hover:border-post-inputBorder hover:bg-post-light disabled:opacity-50"
              >
                {q}
              </button>
            ))}
          </div>
        </div>

        <form
          onSubmit={(e) => {
            e.preventDefault();
            handleSend();
          }}
          className="flex items-center gap-2 border-t border-slate-200 bg-white p-3"
        >
          <input
            type="text"
            value={input}
            maxLength={1200}
            onChange={(e) => setInput(e.target.value)}
            placeholder="Спросите про перерасход, ОПС или меры экономии..."
            className="flex-1 rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-post-blue focus:outline-none focus:ring-2 focus:ring-post-blue/20"
          />
          <button
            type="submit"
            disabled={loading || !input.trim()}
            className="inline-flex items-center justify-center rounded-lg bg-post-blue p-2.5 text-white transition hover:bg-post-navy disabled:opacity-50"
            aria-label="Отправить сообщение"
          >
            <Send className="h-4 w-4" />
          </button>
        </form>
      </aside>
    </div>
  );
}
