/*
 * Zentrale Konfiguration für die Wiki-Audio-Weoberfläche.
 *
 * Diese Datei ist der einzige Ort, an dem die PocketBase-Adresse steht.
 * Für HTTPS später einfach hier die URL austauschen.
 *
 * Override ohne Deploy (z. B. in der Browser-Konsole):
 *   localStorage.setItem("wiki_audio_config", JSON.stringify({ pbUrl: "https://pb.example.org" }));
 */
window.WIKI_AUDIO_CONFIG = {
  pbUrl: "http://192.168.2.10:8090",
  defaultVoice: "qualitaet",
};
