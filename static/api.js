// Funciones compartidas por las pantallas para hablar con el servidor (Flask + MySQL)

// Envía datos al servidor y regresa {ok, error, campo, ...}
function enviarJSON(url, datos, metodo) {
    var opciones = { method: metodo || "POST", headers: { "Content-Type": "application/json" } };
    if (datos) {
        opciones.body = JSON.stringify(datos);
    }
    return fetch(url, opciones).then(function (resp) {
        return resp.json().then(function (cuerpo) {
            cuerpo.ok = resp.ok && cuerpo.ok !== false;
            return cuerpo;
        });
    });
}

function falloConexion() {
    alert("Error: no se pudo comunicar con el servidor. Revisa que Flask y MySQL estén encendidos.");
}

// Guarda un mensaje y recarga la página para mostrar la lista actualizada desde la base de datos
function guardado(texto) {
    sessionStorage.setItem("mensajeGuardado", texto);
    location.reload();
}

// Regresa (y borra) el mensaje que quedó pendiente antes de recargar
function leerGuardado() {
    var texto = sessionStorage.getItem("mensajeGuardado");
    sessionStorage.removeItem("mensajeGuardado");
    return texto;
}
