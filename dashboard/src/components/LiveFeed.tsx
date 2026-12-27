import { MessageSquare, AlertTriangle, User } from 'lucide-react';
import { caseLabel, isLead, cn, deliveryNote, formatDateTime, formatTime, seconds } from '../lib/utils';
import type { Msg } from '../lib/types';
import { Empty } from './Layout';
import { ChannelBadge } from './Communication';

export interface FeedMsg extends Msg { meta?: { model?: string; ms?: number; provider?: string; degraded?: boolean }; }

export const PersonaBadge = ({ meta }: { meta?: FeedMsg['meta'] }) => {
  if (!meta) return null;
  if (meta.degraded) return <span className="text-xs font-semibold px-1.5 py-0.5 rounded bg-yellow-50 text-yellow-700 border border-yellow-200">fallback reply</span>;
  if (!meta.model) return null;
  const provider = meta.provider === 'openai' ? 'OpenAI' : 'Cerebras';
  const time = seconds(meta.ms);
  return (
    <span className="text-xs font-semibold px-1.5 py-0.5 rounded bg-slate-50 text-slate-700 border border-slate-100">
      {provider} {meta.model}{time ? ', ' + time : ''}
    </span>
  );
};

const Tag = ({ text, tone, title }: { text: string; tone: string; title?: string }) => (
  <span title={title} className={`text-xs font-semibold px-1.5 py-0.5 rounded border ${tone}`}>{text}</span>
);

interface ReviewView {
  selected: number | null;
  highlight: boolean;
  evidence: Set<number>;
}
export const LiveFeed = ({ messages, limit = 10, empty, review }: {
  messages: FeedMsg[]; limit?: number; empty?: string; review?: ReviewView;
}) => {
  const shown = review ? messages : messages.slice(-limit);
  if (shown.length === 0) return <Empty text={empty || 'Waiting for the first message'} />;
  return (
    <div tabIndex={0} aria-label="Messages" role="region" className="h-full w-full overflow-y-auto focus-visible:-outline-offset-2 space-y-3 p-1.5 flex flex-col">
      {shown.map((msg) => {
        const isSender = msg.role === 'scammer';
        const isScammer = isSender && isLead(msg, 'confirmed');
        const imported = msg.provenance === 'imported';
        const note = isSender || imported ? null : deliveryNote(msg.delivery, msg.channel);
        const selected = review?.selected === msg.id;
        const actor = isSender ? 'Sender' : 'Assistant';
        const when = imported && msg.source_timestamp ? formatDateTime(msg.source_timestamp)
          : review ? formatDateTime(msg.ts) : formatTime(msg.ts);
        const cut = typeof msg.received_chars === 'number' && msg.received_chars > msg.text.length;
        return (
          <div key={msg.case_id + msg.id} data-message-id={review ? msg.id : undefined}
            aria-current={selected || undefined} tabIndex={review ? -1 : undefined}
            className={cn('flex shrink-0 gap-3 p-3 rounded-xl text-sm max-w-[95%]',
            selected && review?.highlight && 'ring-2 ring-inset ring-blue-600',
            isScammer ? 'bg-red-50 text-red-900 self-start mr-auto border border-red-100 '
              : isSender ? 'bg-white text-slate-800 self-start mr-auto border border-slate-200 '
                : 'bg-blue-50 text-blue-900 self-end ml-auto border border-blue-100 ',
            ['undelivered', 'failed', 'canceled'].includes(msg.delivery || '') && 'border-dashed')}>
            <div className={cn('w-8 h-8 rounded-full hidden sm:flex items-center justify-center shrink-0 border',
              isScammer ? 'bg-white border-red-200 text-red-700' : isSender ? 'bg-slate-50 border-slate-200 text-slate-600'
                : 'bg-white border-blue-200 text-blue-700')}>
              {isScammer ? <AlertTriangle size={14} /> : isSender ? <MessageSquare size={14} /> : <User size={14} />}
            </div>
            <div className="min-w-0">
              <p className="font-semibold text-xs mb-1 flex flex-wrap items-center gap-2">
                <span>{actor}, {imported && !msg.source_timestamp ? 'imported at ' : ''}{when}</span>
                {!review && msg.channel && <ChannelBadge channel={msg.channel} />}
                {imported && <Tag text="Imported" tone="bg-white text-slate-700" />}
                {review && <span>#{msg.id}</span>}
                {selected && <Tag text="Linked message" tone="bg-blue-700 text-white" />}
                {review?.evidence.has(msg.id) && <Tag text="Evidence reference" tone="bg-slate-50 text-slate-700" />}
                {isSender && <Tag {...caseLabel(msg)} />}
                {!isSender && !imported && <PersonaBadge meta={msg.meta} />}
                {note && <Tag text={note.text} tone={note.tone} title="Delivery outcome reported by the channel" />}
                {cut && <Tag text={`stored ${msg.text.length} of ${msg.received_chars} characters`} tone="bg-yellow-50 text-yellow-800 border-yellow-200" />}
              </p>
              <p className="leading-relaxed text-slate-700 break-words whitespace-pre-wrap">{msg.text}</p>
            </div>
          </div>
        );
      })}
    </div>
  );
};
