import { Move } from 'lucide-react';
import { SpherePlaybackButton, useSpherePlayback, WireframeSphere } from '../ui/WireframeSphere';

export function NetworkSphere() {
  const [playing, setPlaying] = useSpherePlayback();

  return <figure className="sphere-stage">
    <WireframeSphere playing={playing} />
    <figcaption className="sphere-controls">
      <span><Move size={13} aria-hidden="true" /> Drag to rotate</span>
      <SpherePlaybackButton playing={playing} onToggle={() => setPlaying((value) => !value)} />
    </figcaption>
  </figure>;
}
