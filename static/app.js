'use strict';

// ======================== 1. Utilidades y comunicación con la API
const $ = (id) => document.getElementById(id);
const TIPO = {
  INCIDENTE: 'Incidente',
  ACCIDENTE: 'Accidente',
  CONDICION_INSEGURA: 'Condición insegura',
};
const PRIO = { ALTA: 'Alta', MEDIA: 'Media', BAJA: 'Baja' };
const ESTADO = {
  REGISTRADO: 'Registrado',
  EN_REVISION: 'En revisión',
  ATENDIDO: 'Atendido',
  PENDIENTE: 'Pendiente de sincronizar',
  CONFIRMAR: 'Requiere confirmación',
};
const ROL = {
  TRABAJADOR_CAMPO: 'Trabajador de campo',
  PREVENCIONISTA: 'Prevencionista',
  SUPERVISOR_SST: 'Supervisor SST',
};
const CAMPO = {
  tipo: 'tipo',
  area: 'área',
  descripcion: 'descripción',
  prioridad: 'prioridad',
  fecha_hora: 'fecha',
  foto: 'fotografía',
  nombre: 'nombre',
  correo: 'correo',
  rol: 'rol',
  contrasena: 'contraseña',
};

// Reglas de negocio (criterios de aceptación)
const DESC_MIN = 20; // HU23: descripción mínima
const FOTO_MAX = 500 * 1024; // HU24: tamaño máximo de la foto (500 KB)
const LADO_MAX = 1600; // HU24: lado mayor de la foto optimizada, en píxeles
const VENTANA_MS = 10 * 60 * 1000; // HU23: ventana para detectar duplicados (10 minutos)
const TOLERANCIA_MS = 5 * 60 * 1000; // HU23: tolerancia del reloj del celular (5 minutos)

// Estado de la aplicación
let user = null; // usuario con sesión iniciada
let remote = []; // reportes recibidos del servidor
let syncing = false; // evita dos sincronizaciones a la vez
let pendienteConfirmar = null; // reporte que espera confirmación de duplicado
const esSupervisor = () => user && user.rol === 'SUPERVISOR_SST';

class HttpError extends Error {
  constructor(status, data) {
    super(data.error || 'No se pudo completar la operación.');
    this.status = status;
    this.data = data;
  }
}

async function api(path, data) {
  let res;
  try {
    res = await fetch('/api/' + path, {
      method: data === undefined ? 'GET' : 'POST',
      headers: data === undefined ? {} : { 'Content-Type': 'application/json' },
      body: data === undefined ? undefined : JSON.stringify(data),
      cache: 'no-store',
    });
  } catch (e) {
    throw new Error('Sin conexión con el servidor.');
  }
  let payload = {};
  try {
    payload = await res.json();
  } catch (e) {
    /* respuesta sin JSON */
  }
  if (!res.ok) throw new HttpError(res.status, payload);
  return payload;
}

function el(tag, text, cls) {
  const e = document.createElement(tag);
  if (text !== undefined && text !== null) e.textContent = text;
  if (cls) e.className = cls;
  return e;
}

function msg(id, text, error = false) {
  $(id).textContent = text;
  $(id).classList.toggle('error', error);
}

function fecha(iso) {
  const d = new Date(iso);
  return isNaN(d) ? iso : d.toLocaleString('es-PE', { dateStyle: 'medium', timeStyle: 'short' });
}

function marcar(formId, campos) {
  document
    .querySelectorAll('#' + formId + ' [data-campo]')
    .forEach((n) => n.classList.toggle('pendiente', (campos || []).includes(n.dataset.campo)));
}

// ======================== 2. Cola local sin conexión (HU05, HU06)
function key() {
  return 'qaly-pendientes:' + user.empresa.id + ':' + user.id;
}

function queue() {
  try {
    return JSON.parse(localStorage.getItem(key()) || '[]');
  } catch (e) {
    return [];
  }
}

function store(items) {
  try {
    localStorage.setItem(key(), JSON.stringify(items));
  } catch (e) {
    throw new Error('No hay espacio en el dispositivo para guardar el reporte sin conexión.');
  }
}

function indicator() {
  if (!user) return;
  $('network').textContent = navigator.onLine
    ? 'Conexión disponible. Si el servidor no responde, el reporte se conserva en este dispositivo.'
    : 'Modo sin conexión: tus reportes se guardan en este dispositivo y se enviarán al recuperar la señal.';
  if (!esSupervisor())
    $('pending').textContent = queue().length + ' reporte(s) pendiente(s) de sincronizar.';
}

async function sync() {
  if (!user || esSupervisor() || syncing) return;
  syncing = true;
  $('sync').disabled = true;
  const identity = user;
  try {
    for (const item of queue()) {
      if (item.requiere_confirmacion) continue;
      try {
        await api('reportes', item);
        if (user !== identity) break;
        store(queue().filter((r) => r.id !== item.id));
      } catch (e) {
        if (e.status === 409 && e.data.posible_duplicado) {
          // HU23 · Escenario 3 durante la sincronización
          store(queue().map((r) => (r.id === item.id ? { ...r, requiere_confirmacion: true } : r)));
          msg('reportMsg', 'Un reporte pendiente parece duplicado; confírmalo en la lista.', true);
          continue;
        }
        if (e.status === 400) {
          // dato inválido: no se reintenta sin corregir
          store(queue().map((r) => (r.id === item.id ? { ...r, error: e.message } : r)));
          continue;
        }
        msg(
          'reportMsg',
          e.status
            ? 'Pendiente: ' + e.message
            : 'Sin conexión: el reporte quedó guardado en el dispositivo y se enviará al recuperar la señal.',
          !!e.status,
        );
        break;
      }
    }
    if (user === identity) await load();
  } finally {
    syncing = false;
    $('sync').disabled = false;
  }
}

// ======================== 3. Lista de reportes (HU04, HU07, HU16)
async function load() {
  if (!user) return;
  try {
    remote = await api('reportes');
    msg('listMsg', 'Reportes actualizados.');
  } catch (e) {
    msg(
      'listMsg',
      e.status ? e.message : 'Sin conexión: se muestran los últimos datos disponibles.',
      !!e.status,
    );
  }
  render();
}

function render() {
  if (!user) return;
  const pendientes = esSupervisor()
    ? []
    : queue().map((r) => ({
        ...r,
        registrado_por: user.nombre,
        estado: r.requiere_confirmacion ? 'CONFIRMAR' : 'PENDIENTE',
        local: true,
      }));
  let lista = [...pendientes, ...remote.filter((r) => !pendientes.some((p) => p.id === r.id))];
  const q = $('query').value.trim().toLowerCase();
  const t = $('fTipo').value;
  const p = $('fPrioridad').value;
  const s = $('fEstado').value;
  lista = lista.filter(
    (r) =>
      (!q || (r.descripcion + ' ' + r.area + ' ' + r.registrado_por).toLowerCase().includes(q)) &&
      (!t || t === r.tipo) &&
      (!p || p === r.prioridad) &&
      (!s || s === r.estado || (s === 'PENDIENTE' && r.estado === 'CONFIRMAR')),
  );
  const peso = { ALTA: 0, MEDIA: 1, BAJA: 2 };
  lista.sort((a, b) =>
    $('orden').value === 'prioridad' && peso[a.prioridad] !== peso[b.prioridad]
      ? peso[a.prioridad] - peso[b.prioridad]
      : new Date(b.fecha_hora) - new Date(a.fecha_hora),
  );
  const cont = $('reports');
  cont.replaceChildren();
  if (!lista.length)
    cont.append(
      el(
        'p',
        remote.length || pendientes.length
          ? 'No existen reportes que coincidan con los filtros.'
          : 'Aún no hay reportes.',
        'muted',
      ),
    );
  for (const r of lista) {
    const card = el('button', undefined, 'report');
    card.type = 'button';
    if (r.tiene_miniatura) {
      const im = el('img', undefined, 'thumb');
      im.alt = 'Miniatura de la evidencia';
      im.loading = 'lazy';
      im.src = '/api/evidencias/' + r.evidencia + '?miniatura=1';
      card.append(im);
    } else if (r.miniatura) {
      const im = el('img', undefined, 'thumb');
      im.alt = 'Miniatura de la evidencia';
      im.src = r.miniatura;
      card.append(im);
    }
    const cuerpo = el('div');
    cuerpo.append(el('h3', TIPO[r.tipo] + ' · ' + r.area));
    const pills = el('p');
    pills.append(
      el('span', PRIO[r.prioridad], 'pill ' + r.prioridad),
      el('span', ESTADO[r.estado], 'pill'),
    );
    cuerpo.append(pills);
    cuerpo.append(
      el('p', r.descripcion.length > 140 ? r.descripcion.slice(0, 139) + '…' : r.descripcion),
    );
    cuerpo.append(el('p', r.registrado_por + ' · ' + fecha(r.fecha_hora), 'muted'));
    if (r.ultimo_comentario)
      cuerpo.append(el('p', 'Comentario del supervisor: ' + r.ultimo_comentario, 'muted'));
    if (r.error) cuerpo.append(el('p', 'No se pudo enviar: ' + r.error, 'error'));
    card.append(cuerpo);
    card.addEventListener('click', () => (r.local ? detalleLocal(r) : abrirDetalle(r.id)));
    cont.append(card);
  }
  indicator();
}

// ======================== 4. Detalle y revisión (HU04, HU07, HU25)
function dl(pares) {
  const d = el('dl');
  for (const [k, v] of pares) d.append(el('dt', k), el('dd', v));
  return d;
}

function detalleLocal(r) {
  const c = $('detalleCuerpo');
  c.replaceChildren(
    el('h2', TIPO[r.tipo]),
    dl([
      ['Descripción', r.descripcion],
      ['Área', r.area],
      ['Prioridad', PRIO[r.prioridad]],
      ['Fecha y hora', fecha(r.fecha_hora)],
      ['Estado', ESTADO[r.estado]],
    ]),
  );
  if (r.foto) {
    const im = el('img');
    im.alt = 'Evidencia fotográfica';
    im.src = r.foto;
    c.append(im);
  }
  if (r.requiere_confirmacion) {
    c.append(
      el(
        'p',
        'Ya registraste un reporte del mismo tipo y área en los últimos 10 minutos. ¿Es un evento distinto?',
      ),
    );
    const si = el('button', 'Sí, enviarlo');
    si.addEventListener('click', () => {
      store(
        queue().map((x) =>
          x.id === r.id ? { ...x, requiere_confirmacion: false, confirmar_duplicado: true } : x,
        ),
      );
      $('detalle').close();
      sync();
    });
    const no = el('button', 'Descartar', 'danger');
    no.style.marginLeft = '8px';
    no.addEventListener('click', () => {
      store(queue().filter((x) => x.id !== r.id));
      $('detalle').close();
      render();
    });
    c.append(si, no);
  } else if (r.error) {
    const no = el('button', 'Descartar reporte', 'danger');
    no.addEventListener('click', () => {
      store(queue().filter((x) => x.id !== r.id));
      $('detalle').close();
      render();
    });
    c.append(no);
  }
  msg('detalleMsg', '');
  $('detalle').showModal();
}

async function abrirDetalle(id) {
  const c = $('detalleCuerpo');
  c.replaceChildren(el('p', 'Cargando…', 'muted'));
  msg('detalleMsg', '');
  $('detalle').showModal();
  try {
    const r = await api('reportes/' + encodeURIComponent(id));
    c.replaceChildren(
      el('h2', TIPO[r.tipo]),
      dl([
        ['Descripción', r.descripcion],
        ['Área', r.area],
        ['Prioridad', PRIO[r.prioridad]],
        ['Fecha y hora', fecha(r.fecha_hora)],
        ['Estado', ESTADO[r.estado]],
        ['Registrado por', r.registrado_por],
        ['Código', r.id],
      ]),
    );
    if (r.evidencia) {
      const im = el('img');
      im.alt = 'Evidencia fotográfica en tamaño completo';
      im.src = '/api/evidencias/' + r.evidencia;
      c.append(im);
    } else c.append(el('p', 'El reporte no tiene fotografía.', 'muted'));
    if (r.revisiones.length) {
      c.append(el('h3', 'Revisiones'));
      for (const v of r.revisiones)
        c.append(
          el(
            'p',
            fecha(v.fecha_hora) +
              ' · ' +
              ESTADO[v.estado] +
              ' · ' +
              v.supervisor +
              (v.comentario ? ': ' + v.comentario : ''),
            'muted',
          ),
        );
    }
    if (esSupervisor()) {
      // HU25 · Escenarios 2 y 3
      const f = el('form');
      f.noValidate = true;
      f.append(el('h3', 'Registrar revisión'));
      const lE = el('label', 'Nuevo estado');
      lE.htmlFor = 'revEstado';
      const sE = el('select');
      sE.id = 'revEstado';
      for (const v of ['EN_REVISION', 'ATENDIDO']) {
        const o = el('option', ESTADO[v]);
        o.value = v;
        sE.append(o);
      }
      const lC = el('label', 'Comentario (obligatorio para marcar como atendido)');
      lC.htmlFor = 'revComentario';
      const tC = el('textarea');
      tC.id = 'revComentario';
      tC.maxLength = 1000;
      const b = el('button', 'Guardar revisión');
      f.append(lE, sE, lC, tC, b);
      f.addEventListener('submit', async (e) => {
        e.preventDefault();
        if (sE.value === 'ATENDIDO' && !tC.value.trim()) {
          tC.classList.add('pendiente');
          return msg(
            'detalleMsg',
            'El comentario es obligatorio para marcar el reporte como atendido.',
            true,
          );
        }
        try {
          await api('reportes/' + encodeURIComponent(id) + '/revision', {
            estado: sE.value,
            comentario: tC.value,
          });
          await load();
          await abrirDetalle(id);
          msg('detalleMsg', 'Revisión registrada.');
        } catch (err) {
          msg('detalleMsg', err.message, true);
        }
      });
      c.append(f);
    }
  } catch (e) {
    c.replaceChildren(el('p', e.message, 'error'));
  }
}

$('cerrarDetalle').addEventListener('click', () => $('detalle').close());

// ======================== 5. Fotografía (HU03, HU24)
function leerComoDataURL(file) {
  return new Promise((ok, mal) => {
    const r = new FileReader();
    r.onload = () => ok(r.result);
    r.onerror = () => mal(new Error('No se pudo leer la imagen.'));
    r.readAsDataURL(file);
  });
}

const bytesDe = (dataUrl) => Math.floor(((dataUrl.length - dataUrl.indexOf(',') - 1) * 3) / 4);

function dibujar(bitmap, lado) {
  const f = Math.min(1, lado / Math.max(bitmap.width, bitmap.height));
  const cv = document.createElement('canvas');
  cv.width = Math.max(1, Math.round(bitmap.width * f));
  cv.height = Math.max(1, Math.round(bitmap.height * f));
  const ctx = cv.getContext('2d');
  ctx.fillStyle = '#fff';
  ctx.fillRect(0, 0, cv.width, cv.height);
  ctx.drawImage(bitmap, 0, 0, cv.width, cv.height);
  return cv;
}

async function prepararFoto(file) {
  if (!file) return {};
  if (!['image/jpeg', 'image/png'].includes(file.type)) {
    const e = new Error('Formato no permitido: adjunta una imagen JPG o PNG.');
    e.campos = ['foto'];
    throw e;
  }
  const bitmap = await createImageBitmap(file);
  let foto;
  if (file.size <= FOTO_MAX && Math.max(bitmap.width, bitmap.height) <= LADO_MAX)
    foto = await leerComoDataURL(file); // HU24 · Escenario 2: sin cambios
  else {
    // HU24 · Escenario 1
    const cv = dibujar(bitmap, LADO_MAX);
    for (let q = 0.85; q >= 0.4; q -= 0.1) {
      foto = cv.toDataURL('image/jpeg', q);
      if (bytesDe(foto) <= FOTO_MAX) break;
    }
    if (bytesDe(foto) > FOTO_MAX) {
      const e = new Error('No se pudo optimizar la imagen a 500 KB.');
      e.campos = ['foto'];
      throw e;
    }
  }
  const miniatura = dibujar(bitmap, 240).toDataURL('image/jpeg', 0.7); // HU24 · Escenario 3
  bitmap.close();
  return { foto, miniatura };
}

// ======================== 6. Registro de reportes (HU02, HU05, HU23)
function validar(item) {
  // también sin conexión (HU23 · Escenario 4)
  const campos = [];
  if (!item.tipo) campos.push('tipo');
  if (!item.area) campos.push('area');
  if (!item.descripcion) campos.push('descripcion');
  if (!item.prioridad) campos.push('prioridad');
  if (campos.length) {
    const e = new Error(
      'Completa los campos obligatorios: ' + campos.map((c) => CAMPO[c]).join(', ') + '.',
    );
    e.campos = campos;
    throw e;
  }
  if (item.descripcion.length < DESC_MIN) {
    const e = new Error('La descripción debe tener al menos ' + DESC_MIN + ' caracteres.');
    e.campos = ['descripcion'];
    throw e;
  }
  if (new Date(item.fecha_hora).getTime() > Date.now() + TOLERANCIA_MS) {
    const e = new Error('La fecha del evento no puede ser futura.');
    e.campos = ['fecha_hora'];
    throw e;
  }
}

function posibleDuplicado(item) {
  const t = new Date(item.fecha_hora).getTime();
  return [...queue(), ...remote].some(
    (r) =>
      r.id !== item.id &&
      r.tipo === item.tipo &&
      r.area.toLowerCase() === item.area.toLowerCase() &&
      Math.abs(new Date(r.fecha_hora).getTime() - t) <= VENTANA_MS,
  );
}

function fechaLocalAhora() {
  const d = new Date();
  d.setMinutes(d.getMinutes() - d.getTimezoneOffset());
  return d.toISOString().slice(0, 16);
}

function limpiarFormulario() {
  $('reportForm').reset();
  $('fecha').value = fechaLocalAhora();
  $('contador').textContent = '';
  marcar('reportForm', []);
}

async function encolar(item) {
  store([...queue(), item]);
  limpiarFormulario();
  msg('reportMsg', 'Reporte guardado en el dispositivo.');
  render();
  await sync();
  if (!queue().some((r) => r.id === item.id))
    msg('reportMsg', 'Reporte registrado y sincronizado.');
}

$('reportForm').addEventListener('submit', async (e) => {
  e.preventDefault();
  if (!user) return;
  $('save').disabled = true;
  $('dupBox').hidden = true;
  try {
    const item = {
      id: crypto.randomUUID(),
      tipo: $('tipo').value,
      area: $('area').value.trim(),
      descripcion: $('descripcion').value.trim(),
      prioridad: $('prioridad').value,
      fecha_hora: $('fecha').value
        ? new Date($('fecha').value).toISOString()
        : new Date().toISOString(),
    };
    validar(item);
    Object.assign(item, await prepararFoto($('foto').files[0]));
    marcar('reportForm', []);
    if (posibleDuplicado(item)) {
      // HU23 · Escenario 3
      pendienteConfirmar = item;
      $('dupText').textContent =
        'Ya registraste un reporte de tipo ' +
        TIPO[item.tipo] +
        ' en "' +
        item.area +
        '" en los últimos 10 minutos. ¿Es un evento distinto?';
      $('dupBox').hidden = false;
      return;
    }
    await encolar(item);
  } catch (err) {
    marcar('reportForm', err.campos);
    msg('reportMsg', 'No se guardó: ' + err.message, true);
  } finally {
    $('save').disabled = false;
  }
});

$('dupSi').addEventListener('click', async () => {
  $('dupBox').hidden = true;
  if (pendienteConfirmar) {
    const it = { ...pendienteConfirmar, confirmar_duplicado: true };
    pendienteConfirmar = null;
    try {
      await encolar(it);
    } catch (e) {
      msg('reportMsg', e.message, true);
    }
  }
});

$('dupNo').addEventListener('click', () => {
  $('dupBox').hidden = true;
  pendienteConfirmar = null;
  msg('reportMsg', 'Registro cancelado.');
});

$('descripcion').addEventListener('input', () => {
  const n = $('descripcion').value.trim().length;
  $('contador').textContent = n < DESC_MIN ? n + '/' + DESC_MIN + ' caracteres mínimos' : '';
});

// ======================== 7. Usuarios de la empresa (HU26)
async function cargarUsuarios() {
  if (!esSupervisor()) return;
  try {
    const lista = await api('usuarios');
    const tb = $('usuarios');
    tb.replaceChildren();
    for (const u of lista) {
      const tr = el('tr');
      tr.append(
        el('td', u.nombre),
        el('td', u.correo),
        el('td', ROL[u.rol]),
        el('td', u.estado === 'ACTIVO' ? 'Activo' : 'Inactivo'),
      );
      const td = el('td');
      if (u.id_usuario !== user.id) {
        const b = el(
          'button',
          u.estado === 'ACTIVO' ? 'Desactivar' : 'Activar',
          u.estado === 'ACTIVO' ? 'danger' : 'secondary',
        );
        b.addEventListener('click', async () => {
          try {
            await api('usuarios/' + u.id_usuario + '/estado', {
              estado: u.estado === 'ACTIVO' ? 'INACTIVO' : 'ACTIVO',
            });
            msg('userMsg', 'Estado actualizado.');
            cargarUsuarios();
          } catch (e) {
            msg('userMsg', e.message, true);
          }
        });
        td.append(b);
      }
      tr.append(td);
      tb.append(tr);
    }
  } catch (e) {
    msg('userMsg', e.message, true);
  }
}

$('userForm').addEventListener('submit', async (e) => {
  e.preventDefault();
  try {
    await api('usuarios', {
      nombre: $('uNombre').value,
      correo: $('uCorreo').value,
      rol: $('uRol').value,
      contrasena: $('uClave').value,
    });
    $('userForm').reset();
    marcar('userForm', []);
    msg('userMsg', 'Usuario registrado. Comunícale su contraseña inicial de forma privada.');
    cargarUsuarios();
  } catch (err) {
    marcar('userForm', err.data && err.data.campos);
    msg('userMsg', err.message, true);
  }
});

// ======================== 8. Sesión (HU01)
function enter(u) {
  user = u;
  remote = [];
  $('login').hidden = true;
  $('app').hidden = false;
  $('logout').hidden = false;
  $('identity').textContent = u.nombre + ' · ' + ROL[u.rol] + ' · ' + u.empresa.razon_social;
  $('panelRegistro').hidden = esSupervisor();
  $('panelUsuarios').hidden = !esSupervisor();
  $('grid').classList.toggle('solo', esSupervisor());
  $('tituloLista').textContent = esSupervisor() ? 'Reportes de la empresa' : 'Mis reportes';
  $('scope').textContent = esSupervisor()
    ? 'Solo se muestran los reportes de ' + u.empresa.razon_social.replace(/\.$/, '') + '.'
    : 'Reportes que registraste, con su estado y el comentario del supervisor.';
  limpiarFormulario();
  render();
  cargarUsuarios();
  if (esSupervisor()) load();
  else sync();
}

$('loginForm').addEventListener('submit', async (e) => {
  e.preventDefault();
  try {
    const u = await api('login', { correo: $('correo').value, contrasena: $('contrasena').value });
    $('contrasena').value = '';
    msg('loginMsg', '');
    enter(u);
  } catch (err) {
    msg('loginMsg', err.message, true);
  }
});

$('logout').addEventListener('click', async () => {
  try {
    await api('logout', {});
  } catch (e) {
    /* la sesión local se cierra igual */
  }
  user = null;
  remote = [];
  $('app').hidden = true;
  $('login').hidden = false;
  $('logout').hidden = true;
  $('identity').textContent = '';
  $('reports').replaceChildren();
  $('usuarios').replaceChildren();
  msg('reportMsg', '');
  msg('loginMsg', 'Sesión cerrada.');
});

// ======================== 9. Arranque
$('sync').addEventListener('click', sync);
for (const id of ['query', 'fTipo', 'fPrioridad', 'fEstado', 'orden'])
  $(id).addEventListener('input', render);
window.addEventListener('online', () => {
  indicator();
  sync();
});
window.addEventListener('offline', indicator);
setInterval(() => {
  if (
    user &&
    !esSupervisor() &&
    navigator.onLine &&
    queue().some((r) => !r.requiere_confirmacion && !r.error)
  )
    sync();
}, 15000);
api('me')
  .then(enter)
  .catch(() => {});
