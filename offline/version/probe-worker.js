// SANDBOX SPIKE ONLY (offline facts, course-and-lab-shared issue 46).
// Option C, route (c): a dedicated or shared worker served from the runtime
// path. It fetches one runtime file and reports whether a saved copy answered
// (the saved copies carry an x-saved-by header).
async function probe() {
  try {
    const response = await fetch(new URL('c-dev.json', self.location), {cache: 'no-store'});
    await response.arrayBuffer();
    return {status: response.status, savedBy: response.headers.get('x-saved-by')};
  } catch (error) {
    return {error: String(error)};
  }
}
self.onmessage = async (event) => self.postMessage(await probe());
self.onconnect = (event) => {
  const port = event.ports[0];
  port.onmessage = async () => port.postMessage(await probe());
};
