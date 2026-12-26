import { MessageSquare, ShieldAlert, User } from 'lucide-react';
import { cn, deliveryNote, formatTime, seconds } from '../lib/utils';
import type { Msg } from '../lib/types';
import { Empty } from './Layout';

export interface FeedMsg extends Msg { meta?: { model?: string; ms?: number; provider?: string; degraded?: boolean }; }

export const PersonaBadge = ({ meta }: { meta?: FeedMsg['meta'] }) => {
  if (!meta) return null;
  if (meta.degraded) return <span className="text-[10px] font-semibold px-1.5 py-0.5 rounded bg-yellow-50 text-yellow-700 border border-yellow-200">fallback reply</span>;
  if (!meta.model) return null;
  const provider = meta.provider === 'openai' ? 'OpenAI' : 'Cerebras';
  const time = seconds(meta.ms);
  return (
    <span className="text-[10px] font-semibold px-1.5 py-0.5 rounded bg-purple-50 text-purple-700 border border-purple-100">
      {provider} {meta.model}{time ? ', ' + time : ''}
    </span>
  );
};

const Tag = ({ text, tone, title }: { text: string; tone: string; title?: string }) => (
  <span title={title} className={`text-[10px] font-semibold px-1.5 py-0.5 rounded border ${tone}`}>{text}</span>
);

/** The sender is called a scammer only once the case verdict is scam. */
function senderLabel(verdict?: string) {
  return verdict === 'scam' ? 'Scammer' : 'Sender';
}

export const LiveFeed = ({ messages, limit = 10, empty }: { messages: FeedMsg[]; limit?: number; empty?: string }) => {
  const shown = messages.slice(-limit);
  if (shown.length === 0) return <Empty text={empty || 'Waiting for the first message'} />;
  return (
    <div className="h-full w-full overflow-y-auto space-y-3 pr-2 pb-2 flex flex-col">
      {shown.map((msg) => {
        const isSender = msg.role === 'scammer';
        const isScammer = isSender && msg.verdict === 'scam';
        const note = isSender ? null : deliveryNote(msg.delivery);
        const cut = typeof msg.received_chars === 'number' && msg.received_chars > msg.text.length;
        return (
          <div key={msg.case_id + msg.id} className={cn('flex gap-3 p-3 rounded-xl text-sm max-w-[90%]',
            isScammer ? 'bg-red-50 text-red-900 self-start mr-auto border border-red-100 shadow-sm'
              : isSender ? 'bg-white text-slate-800 self-start mr-auto border border-slate-200 shadow-sm'
                : 'bg-blue-50 text-blue-900 self-end ml-auto border border-blue-100 shadow-sm',
            note?.text === 'not delivered' && 'opacity-70 border-dashed')}>
            <div className={cn('w-8 h-8 rounded-full flex items-center justify-center shrink-0 border',
              isScammer ? 'bg-white border-red-200 text-red-500' : isSender ? 'bg-slate-50 border-slate-200 text-slate-500'
                : 'bg-white border-blue-200 text-blue-500')}>
              {isScammer ? <ShieldAlert size={14} /> : isSender ? <MessageSquare size={14} /> : <User size={14} />}
            </div>
            <div className="min-w-0">
              <p className="font-semibold text-xs mb-1 opacity-70 flex flex-wrap items-center gap-2">
                <span>{isSender ? senderLabel(msg.verdict) : 'Meena (persona)'}, {formatTime(msg.ts)}</span>
                {!isSender && <PersonaBadge meta={msg.meta} />}
                {note && <Tag text={note.text} tone={note.tone} title="Delivery outcome reported by the channel" />}
                {cut && <Tag text={`stored ${msg.text.length} of ${msg.received_chars} characters`} tone="bg-yellow-50 text-yellow-800 border-yellow-200" />}
              </p>
              <p className="leading-relaxed text-slate-700 break-words">{msg.text}</p>
            </div>
          </div>
        );
      })}
    </div>
  );
};
