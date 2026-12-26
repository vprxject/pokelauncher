//! Puente del online de 3DS: lleva los paquetes de la sala de Azahar entre dos PCs sin abrir puertos.
//!
//!   pokepuente sala PUERTO          el que crea: escribe «LISTO id repetidor»
//!   pokepuente entrar ID REPETIDOR [PUERTO]
//!                                   el que se une: escribe «PUERTO n»; Azahar se conecta a 127.0.0.1:n
//!                                   (el que se pide, si está libre)
//!
//! Los dos escriben «CAMINO directo» o «CAMINO repetidor» y se cierran al cerrarse la entrada estándar.
use std::{
    collections::HashMap,
    net::SocketAddr,
    sync::Arc,
    time::{Duration, Instant},
};

use bytes::{BufMut, Bytes, BytesMut};
use iroh::{
    endpoint::{presets, Connection},
    Endpoint, EndpointAddr, EndpointId, RelayMode, RelayUrl,
};
use tokio::{
    io::AsyncReadExt,
    net::{lookup_host, TcpStream, UdpSocket},
    sync::{Mutex, Semaphore},
    time::timeout,
};

const ALPN: &[u8] = b"pokelauncher/sala-3ds/1";
const MAX_GUESTS: usize = 8;
type Res<T> = Result<T, Box<dyn std::error::Error + Send + Sync>>;

/// Un paquete de la sala no siempre cabe en uno de la conexión: se parte en trozos
/// [número u16, trozo u8, total u8] y se junta al otro lado. Si falta uno, se pierde entero (es UDP).
struct Splitter(u16);

impl Splitter {
    fn split(&mut self, data: &[u8], max: usize) -> Vec<Bytes> {
        self.0 = self.0.wrapping_add(1);
        let size = max.saturating_sub(4).max(1);
        let total = data.len().div_ceil(size).max(1);
        if total > 255 {
            return vec![];
        }
        (0..total)
            .map(|i| {
                let part = &data[i * size..((i + 1) * size).min(data.len())];
                let mut b = BytesMut::with_capacity(part.len() + 4);
                b.put_u16(self.0);
                b.put_u8(i as u8);
                b.put_u8(total as u8);
                b.put_slice(part);
                b.freeze()
            })
            .collect()
    }
}

#[derive(Default)]
struct Joiner(HashMap<u16, Vec<Option<Bytes>>>);

impl Joiner {
    fn add(&mut self, d: Bytes) -> Option<Bytes> {
        if d.len() < 4 {
            return None;
        }
        let (n, i, total) = (u16::from_be_bytes([d[0], d[1]]), d[2] as usize, d[3] as usize);
        if total <= 1 {
            return Some(d.slice(4..));
        }
        if i >= total {
            return None;
        }
        self.0.retain(|k, _| n.wrapping_sub(*k) < 64 || k.wrapping_sub(n) < 64);
        let parts = self.0.entry(n).or_insert_with(|| vec![None; total]);
        if parts.len() != total {
            return None;
        }
        parts[i] = Some(d.slice(4..));
        if parts.iter().any(Option::is_none) {
            return None;
        }
        let parts = self.0.remove(&n)?;
        let mut out = BytesMut::new();
        parts.into_iter().flatten().for_each(|p| out.extend_from_slice(&p));
        Some(out.freeze())
    }
}

/// Pasa paquetes entre la conexión y un socket de este PC. `peer`: a quién se le entregan.
async fn pump(conn: Connection, sock: Arc<UdpSocket>, peer: Arc<Mutex<Option<SocketAddr>>>) {
    let out = async {
        let (mut split, mut buf) = (Splitter(0), vec![0u8; 65535]);
        loop {
            // En Windows, «puerto cerrado» llega como error y no es el final
            let Ok((n, from)) = sock.recv_from(&mut buf).await else {
                tokio::time::sleep(Duration::from_millis(20)).await;
                continue;
            };
            if !from.ip().is_loopback() {
                continue;
            }
            *peer.lock().await = Some(from);
            for d in split.split(&buf[..n], conn.max_datagram_size().unwrap_or(1100)) {
                if conn.send_datagram(d).is_err() && conn.close_reason().is_some() {
                    return;
                }
            }
        }
    };
    let inn = async {
        let mut join = Joiner::default();
        while let Ok(d) = conn.read_datagram().await {
            if let (Some(data), Some(to)) = (join.add(d), *peer.lock().await) {
                let _ = sock.send_to(&data, to).await;
            }
        }
    };
    let watch = async {
        let mut last = "";
        loop {
            let direct = conn.paths().iter().any(|p| p.is_selected() && p.is_ip());
            let now = if direct { "directo" } else { "repetidor" };
            if now != last {
                println!("CAMINO {now}");
                last = now;
            }
            tokio::time::sleep(Duration::from_millis(500)).await;
        }
    };
    tokio::select! { _ = out => {}, _ = inn => {}, _ = watch => {} }
}

/// El repetidor va escrito en la invitación, así que quien crea la sala usa uno solo y fijo: el que antes
/// contesta. iroh elige al arrancar entre los tres primeros que mide y luego puede cambiar de idea.
async fn nearest(urls: Vec<RelayUrl>) -> Option<RelayUrl> {
    let mut tries = tokio::task::JoinSet::new();
    for url in urls {
        tries.spawn(async move {
            let host = url.host_str()?.trim_end_matches('.').to_string();
            let port = url.port_or_known_default()?;
            let addrs: Vec<SocketAddr> = lookup_host((host, port)).await.ok()?.collect();
            // Dos medidas: la primera puede salir lenta por casualidad
            let mut best = None;
            for _ in 0..2 {
                for addr in addrs.iter().take(2) {
                    let start = Instant::now();
                    if let Ok(Ok(_)) = timeout(Duration::from_secs(1), TcpStream::connect(addr)).await {
                        best = Some(best.unwrap_or(Duration::MAX).min(start.elapsed()));
                        break;
                    }
                }
            }
            Some((best?, url))
        });
    }
    let mut found: Vec<(Duration, RelayUrl)> = vec![];
    let _ = timeout(Duration::from_secs(3), async {
        while let Some(r) = tries.join_next().await {
            found.extend(r.ok().flatten());
        }
    })
    .await;
    found.into_iter().min_by_key(|(t, _)| *t).map(|(_, url)| url)
}

async fn endpoint(fixed: bool) -> Res<Endpoint> {
    // Otro repetidor (uno propio) sin tocar el programa; varios, separados por comas
    let mut mode = match std::env::var("POKEPUENTE_REPETIDOR") {
        Ok(list) => {
            let urls: Result<Vec<RelayUrl>, _> = list.split(',').map(|u| u.parse()).collect();
            RelayMode::custom(urls?)
        }
        Err(_) => RelayMode::Default,
    };
    if fixed {
        if let Some(url) = nearest(mode.relay_map().urls()).await {
            mode = RelayMode::custom([url]);
        }
    }
    #[allow(unused_mut)]
    let mut b = Endpoint::builder(presets::Minimal).alpns(vec![ALPN.to_vec()]).relay_mode(mode);
    #[cfg(feature = "prueba")]
    {
        b = b.ca_tls_config(iroh::tls::CaTlsConfig::insecure_skip_verify());
    }
    Ok(b.bind().await?)
}

async fn host(port: u16) -> Res<()> {
    let ep = endpoint(true).await?;
    timeout(Duration::from_secs(15), ep.online()).await.map_err(|_| "sin_repetidor")?;
    let relay = ep.addr().relay_urls().next().cloned().ok_or("sin_repetidor")?;
    println!("LISTO {} {}", ep.id(), relay);
    let room: SocketAddr = ([127, 0, 0, 1], port).into();
    let seats = Arc::new(Semaphore::new(MAX_GUESTS));
    while let Some(incoming) = ep.accept().await {
        let Ok(seat) = seats.clone().try_acquire_owned() else {
            incoming.refuse();
            continue;
        };
        tokio::spawn(async move {
            let _seat = seat;
            let Ok(conn) = incoming.await else { return };
            let Ok(sock) = UdpSocket::bind("127.0.0.1:0").await else { return };
            println!("ENTRA");
            pump(conn, Arc::new(sock), Arc::new(Mutex::new(Some(room)))).await;
            println!("SALE");
        });
    }
    Ok(())
}

async fn join(id: EndpointId, relay: RelayUrl, port: u16) -> Res<()> {
    let ep = endpoint(false).await?;
    timeout(Duration::from_secs(15), ep.online()).await.map_err(|_| "sin_repetidor")?;
    let addr = EndpointAddr::new(id).with_relay_url(relay);
    let conn = timeout(Duration::from_secs(20), ep.connect(addr, ALPN))
        .await
        .map_err(|_| "no_contesta")?
        .map_err(|_| "no_contesta")?;
    let sock = match UdpSocket::bind(("127.0.0.1", port)).await {
        Ok(s) => s,
        Err(_) => UdpSocket::bind("127.0.0.1:0").await?,
    };
    println!("PUERTO {}", sock.local_addr()?.port());
    pump(conn, Arc::new(sock), Arc::new(Mutex::new(None))).await;
    Err("cortado".into())
}

#[tokio::main]
async fn main() {
    let a: Vec<String> = std::env::args().skip(1).collect();
    let work = async {
        match a.iter().map(String::as_str).collect::<Vec<_>>()[..] {
            ["sala", port] => host(port.parse()?).await,
            ["entrar", id, relay] => join(id.parse()?, relay.parse()?, 0).await,
            ["entrar", id, relay, port] => join(id.parse()?, relay.parse()?, port.parse()?).await,
            _ => Err("uso: pokepuente sala PUERTO | entrar ID REPETIDOR [PUERTO]".into()),
        }
    };
    let parent = async {
        let mut b = [0u8; 64];
        while matches!(tokio::io::stdin().read(&mut b).await, Ok(n) if n > 0) {}
    };
    tokio::select! {
        r = work => if let Err(e) = r { println!("ERROR {e}"); std::process::exit(1) },
        _ = parent => std::process::exit(0),
    }
}
