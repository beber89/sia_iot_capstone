const socket = new WebSocket("ws://192.168.0.3:9001/ws");

socket.onopen = () => console.log("Connected");

socket.onmessage = (event) => {
    const message = JSON.parse(event.data);
    console.log(message);
};
