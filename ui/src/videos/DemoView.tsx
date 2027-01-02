import { Button } from '@astryxdesign/core/Button';
import { Banner } from '@astryxdesign/core/Banner';
import { CodeBlock } from '@astryxdesign/core/CodeBlock';
import { EmptyState } from '@astryxdesign/core/EmptyState';
import { Heading } from '@astryxdesign/core/Heading';
import { SegmentedControl, SegmentedControlItem } from '@astryxdesign/core/SegmentedControl';
import { Text } from '@astryxdesign/core/Text';
import { useState } from 'react';

import { sentence } from '../edit/state';
import { editLink } from '../route';
import { type Demo, errorImageUrl, type Kind, thumbnailUrl, type Video, videoUrl } from './demos';
import { length, minute, size } from './format';

function Player({ name, video, autoPlay }: { name: string; video: Video; autoPlay: boolean }) {
  const [failed, setFailed] = useState(false);
  if (failed) {
    return <Banner status="warning" title="This video can't be played"
      description="It may still be being made. If it stays like this, record it again." />;
  }
  return <video src={videoUrl(name, video)} poster={thumbnailUrl(name, video)} controls autoPlay={autoPlay}
    preload="metadata" aria-label={name} onError={() => setFailed(true)} />;
}

function Failure({ name, error }: { name: string; error: NonNullable<Demo['error']> }) {
  return <section className="failure">
    <Heading level={3}>Last failure</Heading>
    {error.image && <img src={errorImageUrl(name, error.image)} alt="The page when the recording failed" />}
    <CodeBlock code={error.text} language="plaintext" width="100%" size="sm" isWrapped maxHeight={420} />
  </section>;
}

export function DemoView({ demo, autoPlay }: { demo: Demo; autoPlay: boolean }) {
  const { name, videos, error } = demo;
  const [first] = useState(videos[0]);
  const [kind, setKind] = useState(first?.kind);  // stay on it, even if the other kind is recorded meanwhile
  if (!kind && videos[0]) setKind(videos[0].kind);
  const video = videos.find((v) => v.kind === kind) ?? videos[0];
  // a recording can be there without a video, if a slide stopped it from being made
  const editable = video?.kind ?? (Object.keys(demo.edit) as Kind[])[0];
  const whyNot = editable && demo.edit[editable];
  return <>
    <header>
      <div>
        <Heading level={2}>{name}</Heading>
        {video && <Text color="secondary">
          {[video.kind === 'real' ? 'Real run' : 'Dry run, no sound', length(video.seconds), size(video.size), minute(video.date)].join(' · ')}
        </Text>}
      </div>
      <div className="row">
        {videos.length > 1 && <SegmentedControl label="Which video" value={video!.kind} onChange={(k) => setKind(k as Kind)}>
          <SegmentedControlItem value="real" label="Real run" />
          <SegmentedControlItem value="dry" label="Dry run" />
        </SegmentedControl>}
        {editable && whyNot === '' && <Button label="Edit" aria-label={`Edit ${name}`} href={editLink(name, editable)} />}
      </div>
    </header>
    {whyNot && <Banner status="info" title="This video can't be edited" description={sentence(whyNot)} />}
    {error && <Banner status="error" title={`The last run failed, ${minute(error.date)}`}
      description={<>{error.summary}{video && <><br />{video.date < error.date
        ? 'This video is from an earlier run.' : 'This video was made since, from the recording.'}</>}</>} />}
    {video && <Player key={video.kind + video.version} name={name} video={video}
      autoPlay={autoPlay && video.version === first?.version} />}
    {!video && editable && whyNot === '' && <Banner status="info" title="There is no video yet, but its recording was kept"
      description="Edit it to put right what stopped the video, then render it." />}
    {!video && !error && !editable && <EmptyState headingLevel={3} title="No video yet" description={<>
      Ask Claude Code to record it, or run<br /><code>showrunner record {name} --dry-run</code></>} />}
    {error && <Failure name={name} error={error} />}
  </>;
}
