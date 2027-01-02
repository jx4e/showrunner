import { Badge } from '@astryxdesign/core/Badge';
import { Button } from '@astryxdesign/core/Button';
import { Banner } from '@astryxdesign/core/Banner';
import { EmptyState } from '@astryxdesign/core/EmptyState';
import { Heading } from '@astryxdesign/core/Heading';
import { List, ListItem } from '@astryxdesign/core/List';
import { Text } from '@astryxdesign/core/Text';
import { useEffect, useRef, useState } from 'react';

import { useStuck } from '../edit/session';
import { editLink, link } from '../route';
import { usePolled } from '../server';
import { DemoView } from './DemoView';
import { type Demo, thumbnailUrl } from './demos';
import { day, length, size } from './format';
import './videos.css';

function Thumbnail({ demo }: { demo: Demo }) {
  const [failed, setFailed] = useState(false);
  const video = demo.videos[0];
  return <div className="thumbnail">
    {video && !failed && <img src={thumbnailUrl(demo.name, video)} alt="" onError={() => setFailed(true)} />}
  </div>;
}

function Row({ demo, isOpen }: { demo: Demo; isOpen: boolean }) {
  const [video] = demo.videos;
  const facts = video ? [length(video.seconds), size(video.size), day(demo.date)] : ['No video yet', day(demo.date)];
  return <ListItem href={link('videos', demo.name)} isSelected={isOpen} label={<span className="name">{demo.name}</span>}
    startContent={<Thumbnail demo={demo} key={video?.version} />}
    description={<span className="facts">
      <span>{facts.join(' · ')}</span>
      <span className="badges">
        {demo.error && <Badge variant="error" label="Failed" />}
        {demo.videos.map((v) => <Badge key={v.kind} variant={v.kind === 'real' ? 'success' : 'neutral'}
          label={v.kind === 'real' ? 'Real run' : 'Dry run'} />)}
      </span>
    </span>} />;
}

export function Videos({ name }: { name: string }) {
  const { data: demos, problem } = usePolled<Demo[]>('/demos');
  const stuck = useStuck();
  const [firstName] = useState(name);
  const [picked, setPicked] = useState(false);  // browsers only let a page play after a click
  const main = useRef<HTMLElement>(null);
  useEffect(() => {
    if (name === firstName && !picked) return;
    setPicked(true);
    main.current?.scrollIntoView();  // on a narrow screen the list is below
  }, [name]);

  // With no name in the address, stay on the demo shown first, even when a newer one appears.
  const [shownFirst, setShownFirst] = useState('');
  const named = demos?.find((d) => d.name === (name || shownFirst));
  const open = name ? named : named ?? demos?.[0];
  if (!name && open && open.name !== shownFirst) setShownFirst(open.name);

  return <div className={demos?.length ? 'videos' : 'videos empty'}>
    {demos && demos.length > 0 && <aside>
      <Heading level={1}>Videos</Heading>
      <List>{demos.map((d) => <Row key={d.name} demo={d} isOpen={d === open} />)}</List>
    </aside>}
    <main ref={main}>
      {problem && <Banner status="error" title={problem} />}
      {stuck.map(([demo, kind, why]) => <Banner key={demo + kind} status="error" title={`Your last change to ${demo} isn't saved yet`}
        description={why} endContent={<Button size="sm" label={`Open ${demo}`} href={editLink(demo, kind)} />} />)}
      {open && <DemoView key={open.name} demo={open} autoPlay={picked} />}
      {demos?.length === 0 && <EmptyState headingLevel={1} title="No videos yet" description={<>
        Ask Claude Code to record a demo of your app, or run <code>showrunner selftest</code> to make an example.
        It will show up here by itself.</>} />}
      {demos && demos.length > 0 && !open && <EmptyState headingLevel={2} title={`${name} isn't here`}
        description="It may have been deleted, or be recording right now." />}
      {!demos && !problem && <Text color="secondary">Loading</Text>}
    </main>
  </div>;
}
