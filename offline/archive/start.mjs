// SANDBOX SPIKE ONLY (offline facts, course-and-lab-shared issue 46).
// Option E launcher: start the runtime from this folder, restore the snapshot
// if the loader accepts it, compile and run C with GCC. ?boot=0 only reports
// that the page loaded. The result goes to window.__result and, when framed,
// to the parent page.
import {exercise} from './offline-lib.mjs';

const boot = new URLSearchParams(location.search).get('boot') !== '0';
const result = boot ? await exercise(new URL('./', location.href).href)
  : {loaded: true, origin: location.origin, secure: isSecureContext};
document.getElementById('log').textContent = JSON.stringify(result, null, 1);
window.__result = result;
if (parent !== window) parent.postMessage(result, '*');
