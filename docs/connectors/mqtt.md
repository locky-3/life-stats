# MQTT

Statquest subscribes to an MQTT broker and records one mean per minute for each
configured topic and sensor kind. It accepts CO₂ (`co2`, ppm), temperature
(`temperature`, °C), and relative humidity (`humidity`, percent). It timestamps
readings when they arrive, emits completed minutes within roughly five seconds,
and sends at most 100 events per batch.

## Set up

1. Set up a broker reachable from Statquest and your sensor. Give the
   Statquest MQTT account permission to subscribe to the sensor topics.
2. Set these values in the Statquest server's `.env`:

   ```dotenv
   STATQUEST_MQTT_HOST=mqtt.example.local
   STATQUEST_MQTT_PORT=1883
   STATQUEST_MQTT_TLS=false
   STATQUEST_MQTT_TOPICS=home/office/co2=co2,home/office/temp=temperature,home/office/humidity=humidity
   ```

   Add `STATQUEST_MQTT_USERNAME` and `STATQUEST_MQTT_PASSWORD` if the broker
   requires authentication. For TLS, set `STATQUEST_MQTT_TLS=true` and use the
   broker's TLS port (often 8883) and certificate hostname. The certificate
   must be trusted by the Statquest runtime.

3. Publish one number on each scalar topic. For a combined JSON payload like
   `{"co2":812,"temperature":22.4,"humidity":41}`, set
   `STATQUEST_MQTT_TOPICS=home/office/scd40=json` and publish on that topic.
   Use literal topic names. Include `mqtt` if using `STATQUEST_CONNECTORS`,
   then restart Statquest.

## ESP32 and SCD40 with ESPHome

Connect the sensor's SDA and SCL to the board's I²C pins. This example uses
GPIO21 and GPIO22 on an ESP32 Dev Module and publishes scalar readings every
15 seconds. Adjust the board and pins for your hardware. Put the Wi-Fi and
broker values in your ESPHome `secrets.yaml`.

```yaml
esphome:
  name: office-air

esp32:
  board: esp32dev
  framework:
    type: esp-idf

wifi:
  ssid: !secret wifi_ssid
  password: !secret wifi_password

mqtt:
  broker: !secret mqtt_host
  username: !secret mqtt_username
  password: !secret mqtt_password
  discovery: false

i2c:
  sda: GPIO21
  scl: GPIO22

sensor:
  - platform: scd4x
    update_interval: 15s
    co2:
      name: Office CO2
      state_topic: home/office/co2
      retain: false
    temperature:
      name: Office Temperature
      state_topic: home/office/temp
      retain: false
    humidity:
      name: Office Humidity
      state_topic: home/office/humidity
      retain: false
```

[ESPHome SCD4x configuration](https://esphome.io/components/sensor/scd4x/) ·
[ESPHome MQTT configuration](https://esphome.io/components/mqtt/)

## Privacy and troubleshooting

Statquest stores the topic, time, and aggregated values in its local database.
Use a broker you control and keep its credentials in the environment. If values
are missing, verify broker reachability from the Statquest container, topic
spelling, publisher activity, and subscription permissions. The connector
ignores retained messages and readings outside 0–50,000 ppm CO₂, −50 to 100 °C,
or 0–100% relative humidity. Invalid readings are reported at debug level
without the payload. The stream reconnects with exponential backoff and emits
any partial minute when stopped.
