// Things that must survive moving between pages: the camera and microphone streams,
// the consent given on the rules page, and a lock that keeps the candidate on the exam page.
export const media = { cam: null, mic: null }
export const flow = { consent: {}, flash: '', examSid: null }

export function stopMedia() {
  ;[media.cam, media.mic].forEach((stream) => stream && stream.getTracks().forEach((t) => t.stop()))
  media.cam = media.mic = null
}

export function snap(video, w = 320, h = 240) {          // one small JPEG, sent to the server and never stored
  const canvas = document.createElement('canvas')
  canvas.width = w
  canvas.height = h
  canvas.getContext('2d').drawImage(video, 0, 0, w, h)
  return canvas.toDataURL('image/jpeg', 0.65)
}