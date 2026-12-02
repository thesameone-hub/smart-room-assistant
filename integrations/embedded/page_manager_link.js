// ESPHome's local Web UI loads this module from the device.
try {
  const response = await fetch("/text_sensor/oled_customization_help", {cache: "no-store"});
  if (response.ok) {
    const {value} = await response.json();
    const target = new URL(value);
    if (["http:", "https:"].includes(target.protocol) && target.hostname &&
        !target.username && !target.password && !target.search) {
      target.hash = "#pages";
      const link = document.createElement("a");
      link.href = target.href;
      link.textContent = "Customize OLED pages and layouts";
      const navigation = document.createElement("nav");
      navigation.setAttribute("aria-label", "Smart Room Assistant");
      navigation.style.padding = "0.75rem 1rem";
      const credits = document.createElement("a");
      credits.href = new URL("/weather-credits.html", target.origin).href;
      credits.textContent = "Weather and air quality credits";
      navigation.append(link, document.createTextNode(" · "), credits);
      const app = document.querySelector("esp-app");
      if (app) app.before(navigation);
    }
  }
} catch {
  // Standalone builds and unavailable dashboard addresses leave the local controls usable.
}
