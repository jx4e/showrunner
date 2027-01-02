import { AlertDialog } from '@astryxdesign/core/AlertDialog';
import { useEffect, useState } from 'react';

import { request } from '../server';
import type { Asking, EditSession } from './session';
import { sentence } from './state';

/** What is left, which ElevenLabs is only asked for now. Nothing waits for the answer. */
function useBalance() {
  const [balance, setBalance] = useState<{ left: number | null; why: string } | null>(null);
  useEffect(() => {
    request<{ left: number | null; why: string }>('/credits', {}).then(setBalance, (e: Error) => setBalance({ left: null, why: e.message }));
  }, []);
  return balance;
}

const list = (rows: Asking['rows']) => rows.map((x) => `${x.key} ${x.characters}`).join(', ');

/** Asks before any credits are spent, with the number of characters that it takes. */
export function Agreement({ session, asking }: { session: EditSession; asking: Asking }) {
  const { line, rows, characters, later } = asking, balance = useBalance();
  const beside = rows.filter((x) => !x.isNew), fresh = rows.filter((x) => x.isNew);
  const left = !balance ? 'Checking how many you have left.'
    : balance.left === null ? `How many you have left can't be shown. ${sentence(balance.why)}`
      : `You have ${balance.left.toLocaleString('en')} characters left.${balance.left < characters ? ' That may not be enough.' : ''}`;
  const what = line !== null
    ? `This generates only this line, so that you can hear it. It is kept, so rendering doesn't pay for it again.${later ? ` Rendering will need ${later} more for the other lines.` : ''}`
    : `${fresh.length ? `New words: ${list(fresh)}. ` : ''}${beside.length ? `Spoken again, to keep the tone the same beside new words: ${list(beside)}.` : ''}`;
  return <AlertDialog isOpen onOpenChange={(open) => { if (!open) session.dontAgree(); }}
    title={`Spend ElevenLabs credits on ${characters} characters?`} description={`${what.trim()} ${left}`}
    actionLabel={`Generate ${characters} characters`} actionVariant="primary" onAction={() => void session.agree()} />;
}
