/** One control per kind of setting. Each shows a computed CSS value and reports a new one. */
import { FileInput } from '@astryxdesign/core/FileInput';
import { SegmentedControl, SegmentedControlItem } from '@astryxdesign/core/SegmentedControl';
import { Selector } from '@astryxdesign/core/Selector';
import { Slider } from '@astryxdesign/core/Slider';
import { Text } from '@astryxdesign/core/Text';
import { TextInput } from '@astryxdesign/core/TextInput';
import { type ReactNode, useEffect, useRef, useState } from 'react';

import { hex, parseGradient, rgba, withAlpha } from './color';
import type { Kind, Setting } from './parts';
import { SYSTEM_FONT } from './preview';

interface ControlProps {
  setting: Setting;
  value: string;
  isDisabled: boolean;
  onChange: (value: string) => void;
  fonts: string[];  // that the theme brings itself
  fontProblem: (font: string) => string;
  uploadProblem: string;
  onUpload: (files: File[]) => Promise<void>;
}

const FONTS = [SYSTEM_FONT, 'Arial', 'Avenir Next', 'Courier New', 'Futura', 'Georgia', 'Gill Sans', 'Helvetica Neue',
  'Inter', 'Palatino', 'Segoe UI', 'Times New Roman', 'Trebuchet MS', 'Verdana'];
const WEIGHTS: Record<string, string> = { 300: 'Light', 400: 'Regular', 500: 'Medium', 600: 'Semibold', 700: 'Bold',
  800: 'Extra bold', 900: 'Black' };

function Swatch({ label, value, isDisabled, onChange }: { label: string; value: string; isDisabled: boolean; onChange: (hex: string) => void }) {
  return <input type="color" aria-label={label} value={value} disabled={isDisabled} onChange={(e) => onChange(e.target.value)} />;
}

function Amount({ label, value, min, max, unit, isDisabled, isLabelHidden = false, onChange }: {
  label: string; value: number; min: number; max: number; unit: string; isDisabled: boolean; isLabelHidden?: boolean;
  onChange: (value: number) => void;
}) {
  return <Slider label={label} isLabelHidden={isLabelHidden} value={value} isDisabled={isDisabled}
    min={Math.min(min, value)} max={Math.max(max, value)}  // a value typed in the CSS may be outside the usual range
    valueDisplay="text" formatValue={(v) => `${Math.round(v)}${unit}`} onChange={onChange} />;
}

function Upload({ label, accept, isMultiple, isDisabled, uploadProblem, onUpload }: {
  label: string; accept: string; isMultiple?: boolean } & Pick<ControlProps, 'isDisabled' | 'uploadProblem' | 'onUpload'>) {
  return <FileInput label={label} isLabelHidden placeholder={label} accept={accept} isMultiple={isMultiple} isDisabled={isDisabled}
    size="sm" value={null} onChange={() => {}} changeAction={async (files) => { if (files) await onUpload([files].flat()); }}
    status={uploadProblem ? { type: 'error', message: uploadProblem } : undefined} />;
}

function Font({ setting, value, isDisabled, onChange, fonts, fontProblem, ...upload }: ControlProps) {
  const [draft, setDraft] = useState<string | null>(null);  // what is being typed, which may not be a font yet
  const input = useRef<HTMLInputElement>(null);
  useEffect(() => input.current!.setAttribute('list', 'fonts'), []);  // TextInput has no prop for it
  const first = value.split(',')[0]!.trim().replace(/^["']|["']$/g, '');
  const font = draft ?? (first === 'system-ui' ? SYSTEM_FONT : first);
  const clean = font.trim().replace(/["'\\;{}]/g, ''), problem = clean && fontProblem(clean);
  return <>
    <TextInput label={setting.label} isLabelHidden value={font} isDisabled={isDisabled} ref={input} autoComplete="off"
      hasSpellCheck={false} onFocus={() => input.current!.select()} onBlur={() => setDraft(null)}
      status={problem ? { type: 'warning', message: problem } : undefined}
      onChange={(text) => {
        setDraft(text);
        const name = text.trim().replace(/["'\\;{}]/g, '');
        if (name) onChange(name === SYSTEM_FONT ? 'system-ui, sans-serif' : `"${name}", sans-serif`);
      }} />
    <datalist id="fonts">{[...new Set([...fonts, ...FONTS])].map((f) => <option key={f} value={f} />)}</datalist>
    <Upload label="Add font files" accept=".woff2,.woff,.ttf,.otf" isMultiple isDisabled={isDisabled} {...upload} />
  </>;
}

function Background({ setting: { label }, value, isDisabled, onChange }: ControlProps) {
  const at = value.lastIndexOf('|'), image = value.slice(0, at), color = value.slice(at + 1);
  const gradient = parseGradient(image);
  const style = gradient ? 'gradient' : image === 'none' ? 'solid' : 'custom';
  const from = hex(gradient?.from ?? color), to = hex(gradient?.to ?? color), angle = gradient?.angle ?? 135;
  const alpha = style === 'solid' ? rgba(color)[3] : 1;
  const setGradient = (a: number, f: string, t: string) => onChange(`linear-gradient(${Math.round(a)}deg, ${f}, ${t})`);
  return <>
    <SegmentedControl label={`${label} style`} layout="fill" value={style} isDisabled={isDisabled}
      onChange={(next) => next === 'solid' ? onChange(from) : next === 'gradient' && setGradient(angle, from, to)}>
      <SegmentedControlItem value="solid" label="Solid" />
      <SegmentedControlItem value="gradient" label="Gradient" />
      {style === 'custom' && <SegmentedControlItem value="custom" label="Custom" />}
    </SegmentedControl>
    {style !== 'custom' && <div className="swatches">
      <Swatch label={`${label} color`} value={from} isDisabled={isDisabled}
        onChange={(c) => gradient ? setGradient(angle, c, to) : onChange(withAlpha(c, alpha))} />
      {gradient && <Swatch label={`${label} second color`} value={to} isDisabled={isDisabled}
        onChange={(c) => setGradient(angle, from, c)} />}
    </div>}
    {gradient && <Amount label="Direction" value={angle} min={0} max={360} unit="°" isDisabled={isDisabled}
      onChange={(a) => setGradient(a, from, to)} />}
    {style === 'solid' && <Amount label="Opacity" value={Math.round(alpha * 100)} min={0} max={100} unit="%" isDisabled={isDisabled}
      onChange={(a) => onChange(withAlpha(from, a / 100))} />}
  </>;
}

/** The name of the file in a url(), or '' for none. */
function fileName(value: string) {
  const name = value.match(/([^/"'()]+)["']?\)$/)?.[1] ?? '';
  try { return decodeURIComponent(name); } catch { return name; }  // a bare % is fine in CSS
}

const PLACES: Record<string, string> = { above: 'Above the heading', 'top left': 'Top left', top: 'Top center', 'top right': 'Top right' };

export const CONTROLS: Record<Kind, (props: ControlProps) => ReactNode> = {
  font: Font,
  background: Background,
  color: ({ setting, value, isDisabled, onChange }) => <div className="swatches">
    <Swatch label={setting.label} value={hex(value)} isDisabled={isDisabled} onChange={(c) => onChange(withAlpha(c, rgba(value)[3]))} />
  </div>,
  size: ({ setting: { label, min = 0, max = 100 }, value, isDisabled, onChange }) =>
    <Amount label={label} isLabelHidden value={parseFloat(value)} min={min} max={max} unit="px" isDisabled={isDisabled}
      onChange={(v) => onChange(`${Math.round(v)}px`)} />,
  weight: ({ setting, value, isDisabled, onChange }) =>
    <Selector label={setting.label} isLabelHidden value={value} isDisabled={isDisabled} onChange={onChange}
      options={Object.entries({ [value]: value, ...WEIGHTS }).map(([v, label]) => ({ value: v, label }))} />,
  align: ({ setting, value, isDisabled, onChange }) =>
    <SegmentedControl label={setting.label} layout="fill" isDisabled={isDisabled} onChange={onChange}
      value={({ start: 'left', end: 'right' } as Record<string, string>)[value] ?? value}>
      <SegmentedControlItem value="left" label="Left" />
      <SegmentedControlItem value="center" label="Center" />
      <SegmentedControlItem value="right" label="Right" />
    </SegmentedControl>,
  logo: ({ value, ...props }) => <>
    {value !== 'none' && <Text size="sm" className="filename">{fileName(value)}</Text>}
    <Upload label={value === 'none' ? 'Add a logo' : 'Replace the logo'} accept=".svg,.png,.jpg,.jpeg,.webp" {...props} />
  </>,
  place: ({ setting, value, isDisabled, onChange }) =>
    <Selector label={setting.label} isLabelHidden value={value} isDisabled={isDisabled} onChange={onChange}
      options={Object.entries({ [value]: value, ...PLACES }).map(([v, label]) => ({ value: v, label }))} />,
};
