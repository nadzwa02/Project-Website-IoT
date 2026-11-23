#include <Arduino.h>
#include <Adafruit_Sensor.h>
#include <DHT.h>
#include <NimBLEDevice.h>
#include <Preferences.h>
#include <ArduinoJson.h>
#include <WiFi.h>
#include <WiFiClientSecure.h>
#include <PubSubClient.h>

// ==================================================
// 1. KONFIGURASI PIN SENSOR JALAS
// ==================================================

#define DHT_PIN       4
#define DHT_TYPE      DHT22

#define MQ2_AO        34
#define MQ2_DO        27

#define FLAME_AO      35
#define FLAME_DO      26

#define BUZZER_PIN    25

// ==================================================
// 2. KONFIGURASI BLE (Nordic UART Service)
// ==================================================

#define BLE_DEVICE_NAME "JALAS_FireDetector"
#define SERVICE_UUID    "6E400001-B5A3-F393-E0A9-E50E24DCCA9E"
#define RX_CHAR_UUID    "6E400002-B5A3-F393-E0A9-E50E24DCCA9E"
#define TX_CHAR_UUID    "6E400003-B5A3-F393-E0A9-E50E24DCCA9E"

// ==================================================
// 3. OBJEK
// ==================================================

DHT dht(DHT_PIN, DHT_TYPE);
Preferences preferences;

WiFiClientSecure espClient;
PubSubClient mqttClient(espClient);

NimBLEServer* pBleServer = nullptr;
NimBLECharacteristic* pTxChar = nullptr;

// ==================================================
// 4. KONFIGURASI WIFI DAN MQTT
// ==================================================

String wifi_ssid = "";
String wifi_password = "";

String mqtt_broker = "ufd1222d.ala.asia-southeast1.emqxsl.com";
int    mqtt_port   = 8883;
String mqtt_user   = "";
String mqtt_password = "";

const char* TOPIC_SENSOR = "jalas/sensor/data";
const char* TOPIC_STATUS = "jalas/status";

// ==================================================
// 5. THRESHOLD SENSOR
// ==================================================

int   ambangAsap       = 500;
int   ambangApi        = 1500;
float ambangSuhu       = 45.0;
float ambangKelembapan = 70.0;

// ==================================================
// 6. VARIABEL SENSOR
// ==================================================

float suhu       = NAN;
float kelembapan = NAN;

int nilaiAsap = 0;
int nilaiApi  = 0;

int statusAsapDigital = HIGH;
int statusApiDigital  = HIGH;

bool bahayaAsap = false;
bool bahayaApi  = false;
bool bahayaSuhu = false;
bool bahaya     = false;

// ==================================================
// 7. TIMER & STATUS KONEKSI
// ==================================================

unsigned long waktuSensor = 0;
unsigned long waktuMQTT   = 0;
unsigned long waktuWiFi   = 0;

const unsigned long intervalSensor = 2000;
const unsigned long intervalMQTT   = 5000;
const unsigned long intervalWiFi   = 10000;

bool wifiSebelumnya = false;
bool mqttSebelumnya = false;

volatile bool bleConnected = false;
bool bleSebelumnya         = false;
unsigned long waktuBleConnect = 0;
bool statusAwalTerkirim    = false;

// Buffer perintah masuk dari BLE (diproses aman di loop utama)
String bleRxBuffer = "";
volatile bool adaPerintahBleBaru = false;
String perintahBleSiap = "";

// ==================================================
// PROTOTYPE FUNGSI
// ==================================================
void kirimBleLine(const String& line);
void kirimStatusWiFi(bool status, String pesan);
void kirimStatusMQTT(bool status, String pesan);
void kirimStatusConfig(bool sukses, String pesan);
void kirimKonfigurasiAktif();
void kirimSemuaStatus();
void hubungkanWiFi();
void hubungkanMQTT();
void prosesDataJson(String data);

// ==================================================
// 8. CALLBACK BLE (NimBLE-Arduino v2.x)
// ==================================================

class JalasBleServerCallbacks : public NimBLEServerCallbacks {
  void onConnect(NimBLEServer* pServer, NimBLEConnInfo& connInfo) override {
    bleConnected = true;
    statusAwalTerkirim = false;
    waktuBleConnect = millis();
    Serial.println("[BLE] Perangkat Flutter terhubung");
  }

  void onDisconnect(NimBLEServer* pServer, NimBLEConnInfo& connInfo, int reason) override {
    bleConnected = false;
    bleRxBuffer = "";
    Serial.println("[BLE] Perangkat Flutter terputus, memulai advertising ulang...");
    NimBLEDevice::startAdvertising();
  }
};

class JalasBleRxCallbacks : public NimBLECharacteristicCallbacks {
  void onWrite(NimBLECharacteristic* pCharacteristic, NimBLEConnInfo& connInfo) override {
    std::string rxVal = pCharacteristic->getValue();
    if (rxVal.empty()) return;

    for (size_t i = 0; i < rxVal.length(); i++) {
      char c = rxVal[i];
      if (c == '\n') {
        bleRxBuffer.trim();
        if (bleRxBuffer.length() > 0) {
          perintahBleSiap = bleRxBuffer;
          adaPerintahBleBaru = true;
        }
        bleRxBuffer = "";
      } else if (c != '\r') {
        bleRxBuffer += c;
        if (bleRxBuffer.length() > 1500) {
          bleRxBuffer = "";
        }
      }
    }
  }
};

// ==================================================
// 9. INISIALISASI BLE (NimBLE)
// ==================================================

void mulaiBLE() {
  NimBLEDevice::init(BLE_DEVICE_NAME);
  NimBLEDevice::setMTU(512);
  NimBLEDevice::setPower(ESP_PWR_LVL_P9);

  pBleServer = NimBLEDevice::createServer();
  pBleServer->setCallbacks(new JalasBleServerCallbacks());

  NimBLEService* pService = pBleServer->createService(SERVICE_UUID);

  // TX Characteristic (Notify: ESP32 -> Flutter)
  pTxChar = pService->createCharacteristic(
    TX_CHAR_UUID,
    NIMBLE_PROPERTY::NOTIFY
  );

  // RX Characteristic (Write: Flutter -> ESP32)
  NimBLECharacteristic* pRxChar = pService->createCharacteristic(
    RX_CHAR_UUID,
    NIMBLE_PROPERTY::WRITE | NIMBLE_PROPERTY::WRITE_NR
  );
  pRxChar->setCallbacks(new JalasBleRxCallbacks());

  pService->start();

  NimBLEAdvertising* pAdvertising = NimBLEDevice::getAdvertising();
  pAdvertising->addServiceUUID(SERVICE_UUID);
  pAdvertising->setName(BLE_DEVICE_NAME);
  pAdvertising->start();

  Serial.println("[BLE] NimBLE Server aktif: " BLE_DEVICE_NAME);
  Serial.printf("[MEM] Free Heap setelah BLE init: %u bytes\n", ESP.getFreeHeap());
}

// ==================================================
// 10. PENGIRIM DATA VIA BLE (CHUNKING AMAN)
// ==================================================

void kirimBleLine(const String& line) {
  if (!bleConnected || pTxChar == nullptr) return;

  String data = line + "\n";
  size_t len = data.length();
  const size_t chunkSize = 180;

  for (size_t i = 0; i < len; i += chunkSize) {
    size_t end = (i + chunkSize < len) ? (i + chunkSize) : len;
    String chunk = data.substring(i, end);
    pTxChar->setValue((uint8_t*)chunk.c_str(), chunk.length());
    pTxChar->notify();
    if (end < len) {
      delay(15);
    }
  }
}

void kirimStatusWiFi(bool status, String pesan) {
  StaticJsonDocument<256> doc;
  doc["type"]      = "STATUS_UPDATE";
  doc["category"]  = "WIFI";
  doc["status"]    = status ? "CONNECTED" : "DISCONNECTED";
  doc["connected"] = status;
  doc["message"]   = pesan;

  if (status) {
    doc["ip"]   = WiFi.localIP().toString();
    doc["ssid"] = wifi_ssid;
  }

  String out;
  serializeJson(doc, out);
  kirimBleLine(out);
}

void kirimStatusMQTT(bool status, String pesan) {
  StaticJsonDocument<256> doc;
  doc["type"]      = "STATUS_UPDATE";
  doc["category"]  = "MQTT";
  doc["status"]    = status ? "CONNECTED" : "DISCONNECTED";
  doc["connected"] = status;
  doc["message"]   = pesan;
  doc["broker"]    = mqtt_broker + ":" + String(mqtt_port);

  String out;
  serializeJson(doc, out);
  kirimBleLine(out);
}

void kirimStatusConfig(bool sukses, String pesan) {
  StaticJsonDocument<256> doc;
  doc["type"]     = "STATUS_UPDATE";
  doc["category"] = "CONFIG";
  doc["status"]   = sukses ? "SUCCESS" : "ERROR";
  doc["message"]  = pesan;

  String out;
  serializeJson(doc, out);
  kirimBleLine(out);
}

void kirimSemuaStatus() {
  kirimStatusWiFi(
    WiFi.status() == WL_CONNECTED,
    WiFi.status() == WL_CONNECTED ? "WiFi terhubung" : "WiFi belum terhubung"
  );

  kirimStatusMQTT(
    mqttClient.connected(),
    mqttClient.connected() ? "Terhubung ke EMQX Cloud" : "MQTT belum terhubung"
  );
}

void kirimTelemetriBle() {
  if (!bleConnected) return;

  StaticJsonDocument<256> doc;
  doc["type"]      = "TELEMETRY";
  doc["suhu"]      = isnan(suhu) ? 0.0 : suhu;
  doc["hum"]       = isnan(kelembapan) ? 0.0 : kelembapan;
  doc["gas"]       = nilaiAsap;
  doc["api"]       = nilaiApi;
  doc["asap"]      = bahayaAsap;
  doc["api_flame"] = bahayaApi;
  doc["bahaya"]    = bahaya;

  String out;
  serializeJson(doc, out);
  kirimBleLine(out);
}

void kirimKonfigurasiAktif() {
  StaticJsonDocument<1024> doc;
  doc["type"] = "CURRENT_CONFIG";

  JsonObject wifi = doc.createNestedObject("wifi");
  wifi["ssid"]     = wifi_ssid;
  wifi["password"] = wifi_password;

  JsonObject mqtt = doc.createNestedObject("mqtt");
  mqtt["broker"]   = mqtt_broker;
  mqtt["port"]     = mqtt_port;
  mqtt["user"]     = mqtt_user;
  mqtt["password"] = mqtt_password;

  JsonObject th = doc.createNestedObject("thresholds");
  th["gas_ppm"]      = ambangAsap;
  th["light_pct"]    = ambangApi;
  th["temp_c"]       = ambangSuhu;
  th["humidity_pct"] = ambangKelembapan;

  String out;
  serializeJson(doc, out);
  kirimBleLine(out);
}

// ==================================================
// 11. MEMUAT & MENYIMPAN KONFIGURASI NVS
// ==================================================

void muatKonfigurasi() {
  preferences.begin("jalas_cfg", false);
  wifi_ssid        = preferences.getString("ssid", "");
  wifi_password    = preferences.getString("pass", "");
  mqtt_broker      = preferences.getString("mq_host", "ufd1222d.ala.asia-southeast1.emqxsl.com");
  mqtt_port        = preferences.getInt("mq_port", 8883);
  mqtt_user        = preferences.getString("mq_user", "");
  mqtt_password    = preferences.getString("mq_pass", "");
  ambangAsap       = preferences.getInt("asap", 500);
  ambangApi        = preferences.getInt("api", 1500);
  ambangSuhu       = preferences.getFloat("suhu", 45.0);
  ambangKelembapan = preferences.getFloat("hum", 70.0);
  preferences.end();

  Serial.println("[NVS] Konfigurasi berhasil dimuat");
}

void simpanKonfigurasi() {
  preferences.begin("jalas_cfg", false);
  preferences.putString("ssid", wifi_ssid);
  preferences.putString("pass", wifi_password);
  preferences.putString("mq_host", mqtt_broker);
  preferences.putInt("mq_port", mqtt_port);
  preferences.putString("mq_user", mqtt_user);
  preferences.putString("mq_pass", mqtt_password);
  preferences.putInt("asap", ambangAsap);
  preferences.putInt("api", ambangApi);
  preferences.putFloat("suhu", ambangSuhu);
  preferences.putFloat("hum", ambangKelembapan);
  preferences.end();

  Serial.println("[NVS] Konfigurasi berhasil disimpan");
}

// ==================================================
// 12. KONEKSI WIFI
// ==================================================

void hubungkanWiFi() {
  if (wifi_ssid.length() == 0) {
    Serial.println("[WIFI] SSID belum dikonfigurasi");
    kirimStatusWiFi(false, "SSID belum dikonfigurasi");
    return;
  }

  Serial.println("\n========== WIFI ==========");
  Serial.print("[WIFI] Menghubungkan ke: ");
  Serial.println(wifi_ssid);

  WiFi.disconnect(false);
  delay(100);
  WiFi.mode(WIFI_STA);
  WiFi.begin(wifi_ssid.c_str(), wifi_password.c_str());

  unsigned long mulai = millis();
  while (WiFi.status() != WL_CONNECTED && millis() - mulai < 20000) {
    delay(500);
    Serial.print(".");
  }
  Serial.println();

  if (WiFi.status() == WL_CONNECTED) {
    wifiSebelumnya = true;
    Serial.println("[WIFI] Berhasil terhubung!");
    Serial.print("[WIFI] IP: ");
    Serial.println(WiFi.localIP());
    kirimStatusWiFi(true, "WiFi berhasil terhubung");
  } else {
    wifiSebelumnya = false;
    Serial.println("[WIFI] Gagal terhubung");
    kirimStatusWiFi(false, "Gagal menghubungkan WiFi");
  }
  Serial.println("==========================");
}

// ==================================================
// 13. KONEKSI MQTT EMQX TLS
// ==================================================

void callbackMQTT(char* topic, byte* payload, unsigned int length) {
  Serial.print("[MQTT] Pesan diterima [");
  Serial.print(topic);
  Serial.print("]: ");
  for (unsigned int i = 0; i < length; i++) {
    Serial.print((char)payload[i]);
  }
  Serial.println();
}

void hubungkanMQTT() {
  if (WiFi.status() != WL_CONNECTED) return;

  if (mqtt_broker.length() == 0) {
    Serial.println("[MQTT] Host broker kosong");
    return;
  }

  Serial.println("\n========== MQTT EMQX ==========");
  Serial.printf("Host: %s:%d (Free Heap: %u bytes)\n",
                mqtt_broker.c_str(), mqtt_port, ESP.getFreeHeap());

  IPAddress brokerIP;
  if (WiFi.hostByName(mqtt_broker.c_str(), brokerIP) != 1) {
    Serial.println("[MQTT] DNS gagal!");
    kirimStatusMQTT(false, "DNS broker gagal");
    return;
  }
  Serial.print("[MQTT] DNS berhasil: ");
  Serial.println(brokerIP);

  // Konfigurasi TLS
  espClient.setInsecure();
  espClient.setHandshakeTimeout(15);

  mqttClient.setServer(mqtt_broker.c_str(), mqtt_port);
  mqttClient.setBufferSize(512);
  mqttClient.setCallback(callbackMQTT);

  String clientId = "JALAS-ESP32-" + String((uint32_t)ESP.getEfuseMac(), HEX);
  Serial.print("[MQTT] Client ID: ");
  Serial.println(clientId);

  bool berhasil = false;
  if (mqtt_user.length() > 0) {
    berhasil = mqttClient.connect(clientId.c_str(), mqtt_user.c_str(), mqtt_password.c_str());
  } else {
    berhasil = mqttClient.connect(clientId.c_str());
  }

  if (berhasil) {
    mqttSebelumnya = true;
    Serial.println("[MQTT] BERHASIL TERHUBUNG ke EMQX!");
    kirimStatusMQTT(true, "Terhubung ke EMQX Cloud");
    mqttClient.publish(TOPIC_STATUS, "ONLINE", true);
  } else {
    mqttSebelumnya = false;
    int rc = mqttClient.state();
    Serial.print("[MQTT] Gagal. RC: ");
    Serial.println(rc);
    kirimStatusMQTT(false, "Koneksi MQTT gagal (RC: " + String(rc) + ")");
  }
  Serial.println("===============================");
}

// ==================================================
// 14. PEMBACAAN SENSOR & DETEKSI BAHAYA
// ==================================================

void bacaSensorDanCekBahaya() {
  float pembacaanSuhu = dht.readTemperature();
  float pembacaanKelembapan = dht.readHumidity();

  if (!isnan(pembacaanSuhu)) suhu = pembacaanSuhu;
  if (!isnan(pembacaanKelembapan)) kelembapan = pembacaanKelembapan;

  nilaiAsap = analogRead(MQ2_AO);
  statusAsapDigital = digitalRead(MQ2_DO);

  nilaiApi = analogRead(FLAME_AO);
  statusApiDigital = digitalRead(FLAME_DO);

  // Gunakan ambang batas analog dari konfigurasi aplikasi (tidak terkunci trimpot DO)
  bahayaAsap = (nilaiAsap >= ambangAsap);
  bahayaApi  = (nilaiApi <= ambangApi);
  bahayaSuhu = (!isnan(suhu) && suhu >= ambangSuhu);
  bahaya     = bahayaAsap || bahayaApi || bahayaSuhu;

  digitalWrite(BUZZER_PIN, bahaya ? HIGH : LOW);

  if (bahaya) {
    Serial.printf("[ALARM] Aktif -> Asap:%d(>=%d:%d) Api:%d(<=%d:%d) Suhu:%.1f(>=%.1f:%d)\n",
                  nilaiAsap, ambangAsap, bahayaAsap,
                  nilaiApi, ambangApi, bahayaApi,
                  isnan(suhu) ? -1.0 : suhu, ambangSuhu, bahayaSuhu);
  }
}

void kirimDataMQTT() {
  if (!mqttClient.connected()) return;

  StaticJsonDocument<512> doc;
  doc["device"]       = "JALAS-ESP32";
  doc["suhu"]         = isnan(suhu) ? -1 : suhu;
  doc["kelembapan"]   = isnan(kelembapan) ? -1 : kelembapan;
  doc["asap_analog"]  = nilaiAsap;
  doc["asap_digital"] = statusAsapDigital;
  doc["api_analog"]   = nilaiApi;
  doc["api_digital"]  = statusApiDigital;
  doc["bahaya_asap"]  = bahayaAsap;
  doc["bahaya_api"]   = bahayaApi;
  doc["bahaya_suhu"]  = bahayaSuhu;
  doc["status"]       = bahaya ? "BAHAYA" : "AMAN";
  doc["buzzer"]       = bahaya ? 1 : 0;
  doc["uptime"]       = millis() / 1000;

  char buffer[512];
  size_t panjang = serializeJson(doc, buffer, sizeof(buffer));

  bool berhasil = mqttClient.publish(TOPIC_SENSOR, buffer, panjang);
  Serial.printf("[MQTT PUB] %s -> %s\n", TOPIC_SENSOR, berhasil ? "OK" : "GAGAL");
}

// ==================================================
// 15. MEMPROSES PERINTAH JSON DARI BLE
// ==================================================

void prosesDataJson(String data) {
  Serial.print("[BLE IN]: ");
  Serial.println(data);

  StaticJsonDocument<1024> doc;
  DeserializationError error = deserializeJson(doc, data);

  if (error) {
    Serial.print("[BLE] JSON error: ");
    Serial.println(error.c_str());
    return;
  }

  String tipe = doc["type"] | "";

  if (tipe == "GET_STATUS") {
    kirimSemuaStatus();
    return;
  }

  if (tipe == "GET_CONFIG") {
    kirimKonfigurasiAktif();
    return;
  }

  if (tipe == "THRESHOLD_UPDATE") {
    if (doc["thresholds"].is<JsonObject>()) {
      JsonObject th = doc["thresholds"];
      if (th.containsKey("gas_ppm"))      ambangAsap       = th["gas_ppm"].as<int>();
      if (th.containsKey("light_pct"))    ambangApi        = th["light_pct"].as<int>();
      if (th.containsKey("temp_c"))       ambangSuhu       = th["temp_c"].as<float>();
      if (th.containsKey("humidity_pct")) ambangKelembapan = th["humidity_pct"].as<float>();
      simpanKonfigurasi();
      kirimStatusConfig(true, "Ambang batas sensor berhasil diperbarui");
      Serial.printf("[THRESHOLD] Asap=%d, Api=%d, Suhu=%.1f, Hum=%.1f\n",
                    ambangAsap, ambangApi, ambangSuhu, ambangKelembapan);
    } else {
      kirimStatusConfig(false, "Data threshold tidak valid");
    }
    return;
  }

  if (tipe != "CONFIG_UPDATE") {
    return;
  }

  bool wifiDiubah = false;
  bool mqttDiubah = false;

  if (doc["wifi"].is<JsonObject>()) {
    JsonObject wifi = doc["wifi"];
    if (wifi.containsKey("ssid")) {
      String s = wifi["ssid"].as<String>();
      if (s.length() > 0 && s != wifi_ssid) {
        wifi_ssid = s;
        wifiDiubah = true;
      }
    }
    if (wifi.containsKey("password")) {
      String p = wifi["password"].as<String>();
      if (p != wifi_password) {
        wifi_password = p;
        wifiDiubah = true;
      }
    }
  }

  if (doc["mqtt"].is<JsonObject>()) {
    JsonObject mqtt = doc["mqtt"];
    if (mqtt.containsKey("broker")) {
      String b = mqtt["broker"].as<String>();
      b.trim();
      b.replace("https://", "");
      b.replace("http://", "");
      b.replace("mqtts://", "");
      b.replace("mqtt://", "");
      while (b.endsWith("/")) {
        b.remove(b.length() - 1);
      }
      if (b != mqtt_broker) {
        mqtt_broker = b;
        mqttDiubah = true;
      }
    }
    if (mqtt.containsKey("port")) {
      int pt = mqtt["port"].as<int>();
      if (pt != mqtt_port) {
        mqtt_port = pt;
        mqttDiubah = true;
      }
    }
    if (mqtt.containsKey("user")) {
      String u = mqtt["user"].as<String>();
      if (u != mqtt_user) {
        mqtt_user = u;
        mqttDiubah = true;
      }
    }
    if (mqtt.containsKey("password")) {
      String mp = mqtt["password"].as<String>();
      if (mp != mqtt_password) {
        mqtt_password = mp;
        mqttDiubah = true;
      }
    }
  }

  if (doc["thresholds"].is<JsonObject>()) {
    JsonObject th = doc["thresholds"];
    if (th.containsKey("gas_ppm"))      ambangAsap       = th["gas_ppm"].as<int>();
    if (th.containsKey("light_pct"))    ambangApi        = th["light_pct"].as<int>();
    if (th.containsKey("temp_c"))       ambangSuhu       = th["temp_c"].as<float>();
    if (th.containsKey("humidity_pct")) ambangKelembapan = th["humidity_pct"].as<float>();
  }

  simpanKonfigurasi();
  kirimStatusConfig(true, "Pengaturan WiFi, MQTT & ambang sensor berhasil disimpan");

  if (wifiDiubah) {
    if (mqttClient.connected()) mqttClient.disconnect();
    wifiSebelumnya = false;
    mqttSebelumnya = false;
    hubungkanWiFi();
  }

  if (mqttDiubah || (wifiDiubah && WiFi.status() == WL_CONNECTED)) {
    if (mqttClient.connected()) mqttClient.disconnect();
    mqttSebelumnya = false;
    waktuMQTT = 0;
    if (WiFi.status() == WL_CONNECTED) {
      hubungkanMQTT();
    }
  }

  kirimSemuaStatus();
}

// ==================================================
// 16. SETUP
// ==================================================

void setup() {
  Serial.begin(115200);
  delay(500);

  muatKonfigurasi();

  dht.begin();
  pinMode(MQ2_DO, INPUT);
  pinMode(FLAME_DO, INPUT);
  pinMode(BUZZER_PIN, OUTPUT);
  digitalWrite(BUZZER_PIN, LOW);

  analogReadResolution(12);
  analogSetPinAttenuation(MQ2_AO, ADC_11db);
  analogSetPinAttenuation(FLAME_AO, ADC_11db);

  // Mulai BLE (NimBLE) terlebih dahulu agar RAM hemat
  mulaiBLE();

  Serial.println("==================================");
  Serial.println("   JALAS FIRE DETECTOR (BLE+TLS)  ");
  Serial.println("==================================");

  if (wifi_ssid.length() > 0) {
    hubungkanWiFi();
    if (WiFi.status() == WL_CONNECTED) {
      hubungkanMQTT();
    }
  }
}

// ==================================================
// 17. LOOP
// ==================================================

void loop() {
  // 1. Proses perintah masuk dari BLE dengan aman di main loop
  if (adaPerintahBleBaru) {
    String cmd = perintahBleSiap;
    adaPerintahBleBaru = false;
    perintahBleSiap = "";
    prosesDataJson(cmd);
  }

  // 2. Kirim status awal saat Flutter baru saja subscribe BLE
  if (bleConnected && !statusAwalTerkirim && (millis() - waktuBleConnect >= 500)) {
    statusAwalTerkirim = true;
    kirimSemuaStatus();
  }

  // 3. Pantau koneksi WiFi
  if (WiFi.status() != WL_CONNECTED) {
    if (wifiSebelumnya) {
      wifiSebelumnya = false;
      kirimStatusWiFi(false, "WiFi terputus");
    }
    if (wifi_ssid.length() > 0 && (millis() - waktuWiFi >= intervalWiFi)) {
      waktuWiFi = millis();
      hubungkanWiFi();
    }
  } else {
    // 4. Pantau koneksi MQTT
    if (!mqttClient.connected()) {
      if (mqttSebelumnya) {
        mqttSebelumnya = false;
        kirimStatusMQTT(false, "MQTT terputus");
      }
      if (millis() - waktuMQTT >= intervalMQTT) {
        waktuMQTT = millis();
        hubungkanMQTT();
      }
    } else {
      mqttClient.loop();
    }
  }

  // 5. Baca sensor & kirim telemetri periodik
  if (millis() - waktuSensor >= intervalSensor) {
    waktuSensor = millis();
    bacaSensorDanCekBahaya();
    kirimTelemetriBle();
    if (mqttClient.connected()) {
      kirimDataMQTT();
    }
  }
}