// Keep the video as the transport, including in the mini player. Use its
// native audio selector when possible. Other browsers and offset playback
// use an audio-only stream from the original, even while playing an MP4 copy.
let audioRoute = null;
let alternateAudio = null;

function setAudioTracks(tracks) {
  playingSession.audioTracks = tracks;
  playingSession.audioOffset = 0;
  byId('audio-options').hidden = !tracks.length;
  if (!tracks.length) return;
  const select = byId('audio-select');
  select.replaceChildren(new Option(tracks.length === 1 ? trackName(tracks[0], 0, true) : 'Player default', ''));
  if (tracks.length > 1) {
    tracks.forEach((track, i) => select.add(new Option(trackName(track, i, true), String(track.index))));
  }
  readNativeAudio();
}

function readNativeAudio(fromControls = false) {
  const tracks = playingSession?.audioTracks;
  if (!tracks?.length || playingSession.copy || alternateAudio || player.audioTracks?.length !== tracks.length) return;
  const current = Array.from(player.audioTracks).findIndex((track) => track.enabled);
  if (current < 0) return;
  const firstRead = playingSession.nativeDefault == null;
  playingSession.nativeDefault ??= current;
  if (tracks.length < 2) return;
  const choice = String(tracks[current].index);
  const select = byId('audio-select');
  if (select.value === choice) return;
  select.value = choice;
  if (fromControls && !firstRead && playingSession.tracksReady &&
      (playingSession.audioChoice || current !== playingSession.nativeDefault)) {
    playingSession.audioChoice = choice;
    playingSession.audioOffset = playingSession.audioOffsets[choice] || 0;
    if (playingSession.audioOffset) applyAudioTrack();
    updateTimingControls();
    rememberTracks({ audioOnly: true });
  }
}

function stopAudioTrack() {
  const stream = alternateAudio;
  if (!stream) return;
  alternateAudio = null;
  clearInterval(stream.timer);
  stream.audio.pause();
  stream.audio.removeAttribute('src');
  stream.audio.load();
  if (audioRoute) audioRoute.gain.value = 1;
}

function audioTrackError(stream) {
  if (stream !== alternateAudio) return;
  stopAudioTrack();
  byId('audio-select').value = '';
  playingSession.audioOffset = 0;
  readNativeAudio();
  updateTimingControls();
  toast('Could not play this audio track. Restored the player audio.', true);
}

function syncTrackVolume() {
  const audio = alternateAudio?.audio;
  if (!audio) return;
  audio.muted = player.muted;
  audio.volume = player.volume;
  audio.playbackRate = player.playbackRate;
}

function syncAudio(force = false) {
  const stream = alternateAudio;
  if (!stream) return;
  if (force) stream.seek = true;
  const { audio } = stream;
  const target = player.currentTime - playingSession.audioOffset / 1000;
  if (player.paused || player.seeking || player.ended || player.error || player.readyState < 3 || target < 0 ||
      (Number.isFinite(player.duration) && target >= player.duration)) {
    if (!audio.paused) audio.pause();
    return;
  }
  const position = target - stream.start;
  const drift = position - audio.currentTime;
  // Seek inside the existing buffer first. A large jump outside it requires
  // a new stream starting at the requested time, not a download from zero.
  if (!audio.hasAttribute('src') || stream.seek || (audio.readyState >= 2 && !audio.seeking && Math.abs(drift) > 0.085)) {
    const ranges = audio.seekable;
    let canSeek = false;
    for (let i = 0; i < ranges.length; i++) {
      if (position >= ranges.start(i) && position < ranges.end(i)) canSeek = true;
    }
    if (canSeek) {
      audio.currentTime = position;
    } else if (stream.seek || !audio.hasAttribute('src') || position < 0 ||
        (!audio.ended && Math.abs(drift) > 0.25 && performance.now() - stream.loadedAt > 1500)) {
      stream.start = target;
      stream.loadedAt = performance.now();
      audio.src = `/api/videos/${state.currentVideo.id}/audio/${stream.index}?start=${target.toFixed(3)}`;
      syncTrackVolume();
    }
    stream.seek = false;
  }
  if (audio.paused && !audio.ended) {
    audio.play().catch((error) => {
      if (error.name !== 'AbortError') audioTrackError(stream);
    });
  }
}

function applyAudioTrack() {
  const tracks = playingSession?.audioTracks;
  if (!tracks?.length) return;
  const choice = byId('audio-select').value;
  const native = !playingSession.copy && player.audioTracks?.length === tracks.length;
  const original = playingSession.copy ? 0 : playingSession.nativeDefault ?? tracks.findIndex((track) => track.default);
  const position = choice ? tracks.findIndex((track) => String(track.index) === choice) : Math.max(0, original);
  if (!playingSession.audioOffset && (native || !choice || (playingSession.copy && position === 0))) {
    stopAudioTrack();
    if (native) {
      for (let i = 0; i < tracks.length; i++) player.audioTracks[i].enabled = i === position;
    }
    return;
  }
  const index = tracks[position].index;
  if (alternateAudio?.index === index) {
    syncAudio(true);
    return;
  }
  stopAudioTrack();
  const stream = alternateAudio = { index, audio: new Audio(), start: 0 };
  try {
    // Silence only the original output. The video element's mute button and
    // volume slider must still represent the user's settings.
    if (!audioRoute) {
      const context = new AudioContext();
      const gain = context.createGain();
      context.createMediaElementSource(player).connect(gain).connect(context.destination);
      audioRoute = gain;
    }
    audioRoute.context.resume().catch(() => audioTrackError(stream));
    audioRoute.gain.value = 0;
    stream.audio.addEventListener('loadedmetadata', syncTrackVolume);
    stream.audio.addEventListener('error', () => audioTrackError(stream));
    stream.timer = setInterval(syncAudio, 80);
    syncAudio();
  } catch {
    audioTrackError(stream);
  }
}

function setupTrackAudio() {
  byId('audio-select').addEventListener('change', () => {
    const choice = playingSession.audioChoice = byId('audio-select').value;
    playingSession.audioOffset = playingSession.audioOffsets[choice] || 0;
    applyAudioTrack();
    updateTimingControls();
    rememberTracks({ audioOnly: true });
  });
  player.audioTracks?.addEventListener('change', () => readNativeAudio(true));
  player.addEventListener('loadedmetadata', () => {
    if (playingSession?.audioTracks) {
      if (byId('audio-select').value || playingSession.audioOffset) applyAudioTrack();
      else readNativeAudio();
    }
  });
  for (const event of ['pause', 'waiting', 'seeking', 'ended', 'emptied', 'error']) {
    player.addEventListener(event, () => alternateAudio?.audio.pause());
  }
  player.addEventListener('seeked', () => syncAudio(true));
  player.addEventListener('playing', () => {
    if (audioRoute?.context.state === 'suspended') audioRoute.context.resume().catch(() => {});
    syncAudio();
  });
  player.addEventListener('ratechange', syncTrackVolume);
  player.addEventListener('volumechange', syncTrackVolume);
}
