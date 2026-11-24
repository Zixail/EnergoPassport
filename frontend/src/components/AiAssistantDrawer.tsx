import React, { useState } from 'react';
import { Bot, Loader2, Send, Sparkles, X } from 'lucide-react';
import { sendAiChatMessage } from '../api/client';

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
}

const DEFAULT_SUGGESTIONS = [
  'Какие ОПС дают наибольший перерасход тепла и электроэнергии?',
  'Какие меры окупаются быстрее чем за 12 месяцев?',
  'Есть ли риски по линии СБ или ИТ (ночное потребление)?',
];

export const AiAssistantDrawer: React.FC<AiAssistantDrawerProps> = ({
  isOpen,
  onClose,
  selectedOfficeId,
  selectedRegionId,
}) => {
  const [messages, setMessages] = useState<ChatMessage[]>([
    {
      id: 'welcome',
      sender: 'assistant',
      text: 'Здравствуйте! Я ИИ-помощник энергоменеджера «Почта.ЭнергоПаспорт». Работаю на локальных и российских моделях (Ollama / GigaChat / аналитический fallback) с опорой на фактические показания счётчиков ОПС.',
      provider: 'system_ready',
    },
  ]);
  const [input, setInput] = useState('');
  const [suggestions, setSuggestions] = useState<string[]>(DEFAULT_SUGGESTIONS);
  const [loading, setLoading] = useState(false);

  if (!isOpen) {
    return null;
  }

  const handleSend = async (promptText?: string) => {
    const text = (promptText ?? input).trim();
    if (!text || loading) {
      return;
    }

    const userMsg: ChatMessage = {
      id: `u-${Date.now()}`,
      sender: 'user',
      text,
    };
    setMessages((prev) => [...prev, userMsg]);
    if (!promptText) {
      setInput('');
    }
    setLoading(true);

    try {
      const res = await sendAiChatMessage({
        message: text,
        office_id: selectedOfficeId,
        region_id: selectedRegionId,
      });
      setMessages((prev) => [
        ...prev,
        {
          id: `a-${Date.now()}`,
          sender: 'assistant',
          text: res.reply,
          provider: res.provider,
        },
      ]);
      if (res.suggested_questions?.length) {
        setSuggestions(res.suggested_questions);
      }
    } catch (err) {
      const errorText =
        err instanceof Error
          ? err.message
          : 'Не удалось получить ответ от сервиса ИИ-ассистента.';
      setMessages((prev) => [
        ...prev,
        {
          id: `e-${Date.now()}`,
          sender: 'assistant',
          text: `Локальный стенд API пока не отвечает: ${errorText}`,
          provider: 'offline_fallback',
        },
      ]);
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-slate-900/40 backdrop-blur-[1px]">
      <aside className="flex h-full w-full max-w-md flex-col bg-white shadow-2xl">
        <div className="flex items-center justify-between bg-post-blue px-5 py-4 text-white">
          <div className="flex items-center gap-2.5">
            <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-white/15">
              <Bot className="h-5 w-5" />
            </div>
            <div>
              <h2 className="text-sm font-semibold">ИИ-помощник энергоменеджера</h2>
              <p className="text-xs text-blue-100">ГОСТ Р ИСО 50001 • РФ-модели / локальный контур</p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1.5 text-blue-100 transition hover:bg-white/15 hover:text-white"
            aria-label="Закрыть панель ИИ-помощника"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        <div className="flex-1 space-y-3 overflow-y-auto bg-post-surface p-4">
          {messages.map((msg) => (
            <div
              key={msg.id}
              className={`flex flex-col ${msg.sender === 'user' ? 'items-end' : 'items-start'}`}
            >
              <div
                className={`max-w-[88%] rounded-2xl px-3.5 py-2.5 text-sm leading-relaxed shadow-sm ${
                  msg.sender === 'user'
                    ? 'bg-post-blue text-white'
                    : 'border border-slate-200 bg-white text-slate-800'
                }`}
              >
                <p className="whitespace-pre-line">{msg.text}</p>
                {msg.provider && (
                  <span className="mt-1.5 inline-block rounded bg-slate-100 px-1.5 py-0.5 text-[10px] font-medium text-slate-500">
                    Источник: {msg.provider}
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

        <div className="border-t border-slate-200 bg-post-warm/60 px-4 py-2.5">
          <div className="mb-1.5 flex items-center gap-1 text-[11px] font-medium text-slate-600">
            <Sparkles className="h-3.5 w-3.5 text-post-blue" />
            Быстрые вопросы:
          </div>
          <div className="flex flex-wrap gap-1.5">
            {suggestions.map((q) => (
              <button
                key={q}
                type="button"
                onClick={() => void handleSend(q)}
                disabled={loading}
                className="rounded-full border border-blue-200 bg-white px-2.5 py-1 text-left text-xs text-post-navy transition hover:border-post-blue hover:bg-post-light disabled:opacity-50"
              >
                {q}
              </button>
            ))}
          </div>
        </div>

        <form
          onSubmit={(e) => {
            e.preventDefault();
            void handleSend();
          }}
          className="flex items-center gap-2 border-t border-slate-200 bg-white p-3"
        >
          <input
            type="text"
            value={input}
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
};
