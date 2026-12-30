/**
 * Convert any recorded browser audio Blob (e.g. audio/webm;codecs=opus)
 * into a 16kHz mono 16-bit PCM WAV Blob accepted by Sarvam AI Speech-to-Text.
 */
export async function convertBlobToWav(blob) {
  const arrayBuffer = await blob.arrayBuffer()
  const AudioCtx = window.AudioContext || window.webkitAudioContext
  if (!AudioCtx) {
    throw new Error('Web Audio API is not supported in this browser.')
  }

  const audioCtx = new AudioCtx()
  try {
    const decoded = await audioCtx.decodeAudioData(arrayBuffer)
    const targetSampleRate = 16000
    const length = Math.max(1, Math.ceil(decoded.duration * targetSampleRate))

    // Downmix & resample to 16kHz mono using OfflineAudioContext
    const OfflineCtx = window.OfflineAudioContext || window.webkitOfflineAudioContext
    let monoSamples

    if (OfflineCtx) {
      const offline = new OfflineCtx(1, length, targetSampleRate)
      const source = offline.createBufferSource()
      source.buffer = decoded
      source.connect(offline.destination)
      source.start(0)
      const rendered = await offline.startRendering()
      monoSamples = rendered.getChannelData(0)
    } else {
      monoSamples = decoded.getChannelData(0)
    }

    const wavBuffer = encodePcmWav(monoSamples, OfflineCtx ? targetSampleRate : decoded.sampleRate)
    return new Blob([wavBuffer], { type: 'audio/wav' })
  } finally {
    await audioCtx.close().catch(() => {})
  }
}

function encodePcmWav(samples, sampleRate) {
  const buffer = new ArrayBuffer(44 + samples.length * 2)
  const view = new DataView(buffer)

  writeAscii(view, 0, 'RIFF')
  view.setUint32(4, 36 + samples.length * 2, true)
  writeAscii(view, 8, 'WAVE')
  writeAscii(view, 12, 'fmt ')
  view.setUint32(16, 16, true) // PCM header length
  view.setUint16(20, 1, true) // PCM format
  view.setUint16(22, 1, true) // mono
  view.setUint32(24, sampleRate, true)
  view.setUint32(28, sampleRate * 2, true) // byte rate
  view.setUint16(32, 2, true) // block align
  view.setUint16(34, 16, true) // bits per sample
  writeAscii(view, 36, 'data')
  view.setUint32(40, samples.length * 2, true)

  let offset = 44
  for (let i = 0; i < samples.length; i++, offset += 2) {
    const s = Math.max(-1, Math.min(1, samples[i]))
    view.setInt16(offset, s < 0 ? s * 0x8000 : s * 0x7fff, true)
  }

  return buffer
}

function writeAscii(view, offset, text) {
  for (let i = 0; i < text.length; i++) {
    view.setUint8(offset + i, text.charCodeAt(i))
  }
}
