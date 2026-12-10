import React from 'react';
import {Composition} from 'remotion';
import {Demo, TOTAL} from './Demo';
import {RealDemo, REAL_TOTAL, RealDemoMeta, REAL_META_TOTAL, REAL_META_FPS} from './RealDemo';
export const Root: React.FC = () => (
  <>
    <Composition id="Demo" component={Demo} durationInFrames={TOTAL} fps={30} width={1920} height={1080} />
    <Composition id="RealDemo" component={RealDemo} durationInFrames={REAL_TOTAL} fps={30} width={1920} height={1080} />
    <Composition id="RealDemoMeta" component={RealDemoMeta} durationInFrames={REAL_META_TOTAL} fps={REAL_META_FPS} width={1920} height={1080} />
  </>
);
