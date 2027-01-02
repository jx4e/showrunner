/** The parts of a video that can be clicked and edited, and the settings each one has. */
export type Kind = 'font' | 'size' | 'weight' | 'color' | 'align' | 'background' | 'logo' | 'place';

export interface Setting {
  name: string;  // the CSS variable it writes
  label: string;
  kind: Kind;
  /** The computed style to read, if not the kind's usual one. */
  prop?: 'borderTopLeftRadius' | 'borderTopColor' | 'height';
  /** It is the logo's, which the card draws as its ::before. */
  ofLogo?: true;
  min?: number;
  max?: number;
}

export interface Part {
  label: string;
  hint?: string;
  /** The element whose look the controls show. Without one, the variable itself is read. */
  el?: string;
  settings: Setting[];
}

export type PartId = 'all' | 'card' | 'heading' | 'subtitle' | 'caption' | 'callout' | 'marker' | 'spotlight' | 'ring' | 'click';
export type SampleId = 'heading' | 'subtitle' | 'caption';

const text = (part: SampleId | 'callout' | 'marker', min: number, max: number): Setting[] => [
  { name: `--${part}-font`, label: 'Font', kind: 'font' },
  { name: `--${part}-size`, label: 'Size', kind: 'size', min, max },
  { name: `--${part}-weight`, label: 'Weight', kind: 'weight' },
  { name: `--${part}-color`, label: 'Text color', kind: 'color' },
];

export const PARTS: Record<PartId, Part> = {
  all: {
    label: 'Everything',
    hint: 'Click any part of the preview to edit just that part. These apply wherever a part has no setting of its own.',
    settings: [
      { name: '--font', label: 'Font', kind: 'font' },
      { name: '--text', label: 'Text color', kind: 'color' },
      { name: '--accent', label: 'Highlight, click and arrow color', kind: 'color' },
    ],
  },
  card: {
    label: 'Title card',
    el: '.card',
    settings: [
      { name: '--card-background', label: 'Background', kind: 'background' },
      { name: '--card-align', label: 'Alignment', kind: 'align' },
      { name: '--logo', label: 'Logo', kind: 'logo', ofLogo: true },
      { name: '--logo-size', label: 'Logo height', kind: 'size', prop: 'height', min: 40, max: 400, ofLogo: true },
      { name: '--logo-position', label: 'Logo position', kind: 'place', ofLogo: true },
    ],
  },
  heading: { label: 'Heading', el: '#heading', settings: text('heading', 40, 200) },
  subtitle: { label: 'Subtitle', el: '#subtitle', settings: text('subtitle', 20, 100) },
  caption: {
    label: 'Caption',
    el: '#caption',
    settings: [
      ...text('caption', 24, 64),
      { name: '--caption-background', label: 'Background', kind: 'background' },
      { name: '--caption-radius', label: 'Corner rounding', kind: 'size', prop: 'borderTopLeftRadius', min: 0, max: 40 },
    ],
  },
  callout: {
    label: 'Callout',
    hint: 'A label that points at something in the app.',
    el: '.callout',
    settings: [
      ...text('callout', 24, 48),
      { name: '--callout-background', label: 'Background', kind: 'background' },
      { name: '--callout-radius', label: 'Corner rounding', kind: 'size', prop: 'borderTopLeftRadius', min: 0, max: 40 },
      { name: '--callout-arrow', label: 'Arrow and border color', kind: 'color', prop: 'borderTopColor' },
    ],
  },
  marker: {
    label: 'Step number',
    hint: 'Numbers things in the app, one after the other. It looks like a callout unless you change it.',
    el: '.marker',
    settings: [
      ...text('marker', 24, 48),
      { name: '--marker-background', label: 'Background', kind: 'background' },
      { name: '--marker-border', label: 'Border color', kind: 'color', prop: 'borderTopColor' },
    ],
  },
  spotlight: {
    label: 'Spotlight',
    hint: 'Dims everything in the app but one thing.',
    settings: [
      { name: '--spotlight-dim', label: 'Color of the dimmed part', kind: 'color' },
      { name: '--spotlight-edge', label: 'Edge color', kind: 'color' },
      { name: '--spotlight-radius', label: 'Corner rounding', kind: 'size', min: 0, max: 40 },
    ],
  },
  ring: {
    label: 'Highlight',
    hint: 'Drawn around whatever the video points out.',
    settings: [{ name: '--ring-color', label: 'Color', kind: 'color' }],
  },
  click: {
    label: 'Click',
    hint: 'Pulses under the cursor on each click.',
    settings: [{ name: '--click-color', label: 'Color', kind: 'color' }],
  },
};

export const PART_IDS = Object.keys(PARTS) as PartId[];
