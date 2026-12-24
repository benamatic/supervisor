// The browser and the component check use the same playback state.
function createPlayback(sink) {
    let state = "Playing";
    let queue = ["next"];
    return {
        cancel() {
            queue = [];
            sink.stop();
            state = "Cancelled";
        },
        snapshot() {
            return {state, queue: [...queue]};
        }
    };
}

if (typeof module !== "undefined") module.exports = {createPlayback};
