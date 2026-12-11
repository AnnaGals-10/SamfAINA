// Configuració llesta per empaquetar com a app nativa iOS/Android amb Capacitor:
//   npm install @capacitor/core @capacitor/cli @capacitor/ios @capacitor/android
//   npm run build && npx cap sync

const config = {
  appId: "cat.samfaina.subtitols",
  appName: "SamfAINA",
  webDir: "dist",
  server: {
    androidScheme: "https",
    iosScheme: "https",
  },
  ios: {
    contentInset: "always",
    backgroundColor: "#050505",
  },
  android: {
    backgroundColor: "#050505",
  },
};

export default config;
