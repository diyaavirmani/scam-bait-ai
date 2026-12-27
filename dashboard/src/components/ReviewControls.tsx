import { useRef, useState } from 'react';

type Decision = 'confirmed' | 'rejected' | 'corrected' | 'cleared';

interface Props {
  disabled: boolean;
  supported: boolean;
  transcriptionOnly?: boolean;
  decision?: string | null;
  options: {value: string; label: string}[];
  save: (decision: Decision, replacement?: string) => void;
}

export function ReviewControls({ disabled, supported, transcriptionOnly, decision, options, save }: Props) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [replacement, setReplacement] = useState('');
  return <div className="flex flex-wrap gap-2 mt-3 text-[13px]">
    {transcriptionOnly && <p className="w-full">Confirming the wording keeps this withdrawn value excluded from current evidence and links.</p>}
    <button disabled={disabled || !supported || decision === 'confirmed'} onClick={() => save('confirmed')}
      className="min-h-10 px-2.5 py-2 rounded-lg border border-blue-200 hover:enabled:bg-blue-100 bg-blue-50 font-semibold text-blue-800 disabled:opacity-50">{transcriptionOnly ? 'Confirm wording only' : 'Confirm evidence'}</button>
    <button disabled={disabled || decision === 'rejected'} onClick={() => save('rejected')}
      className="min-h-10 px-2.5 py-2 rounded-lg border border-red-200 hover:enabled:bg-red-100 bg-red-50 font-semibold text-red-800 disabled:opacity-50">Reject evidence</button>
    {!!options.length && <button disabled={disabled} className="secondary text-[13px]"
      onClick={() => { setReplacement(''); dialog.current?.showModal(); }}>Correct value</button>}
    {decision && <button disabled={disabled} className="source-link" onClick={() => save('cleared')}>Clear review</button>}
    <dialog ref={dialog} aria-label="Correct evidence" className="m-auto w-96 max-w-[92vw] rounded-xl border p-5 text-slate-800 backdrop:bg-slate-900/40">
      <form method="dialog">
        <h3 className="text-base font-semibold">Correct evidence</h3>
        <p className="my-3">Choose an existing source. The original value and earlier decisions will remain visible.</p>
        <label className="block">Supported replacement
          <select value={replacement} className="data-input block my-2"
            onChange={e => setReplacement(e.target.value)}>
            <option value="">Select an observation</option>
            {options.map(opt => <option value={opt.value} key={opt.value}>{opt.label}</option>)}
          </select>
        </label>
        <div className="mt-4 flex flex-wrap gap-3 justify-end">
          <button className="p-2">Cancel</button>
          <button disabled={disabled || !options.some(opt => opt.value === replacement)} className="action"
            type="button" onClick={() => { dialog.current?.close(); save('corrected', replacement); }}>Save correction</button>
        </div>
      </form>
    </dialog>
  </div>;
}
