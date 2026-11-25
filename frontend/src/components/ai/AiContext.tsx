import { createContext, useContext } from 'react';

export interface AiAskRequest {
  /** Меняется при каждом новом вопросе, чтобы панель отправила его один раз. */
  id: number;
  question: string;
  officeId?: number;
}

interface AiContextValue {
  /** Открыть панель ИИ-помощника и сразу задать вопрос. */
  ask: (question: string, officeId?: number) => void;
}

export const AiContext = createContext<AiContextValue | null>(null);

export function useAskAi(): AiContextValue['ask'] {
  const ctx = useContext(AiContext);
  if (!ctx) {
    throw new Error('useAskAi должен вызываться внутри AppLayout');
  }
  return ctx.ask;
}
