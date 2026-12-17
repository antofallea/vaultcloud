import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import 'providers/cloud_provider.dart';
import 'screens/home_shell.dart';
import 'screens/login_screen.dart';
import 'screens/server_connect_screen.dart';
import 'services/api_service.dart';

void main() {
  WidgetsFlutterBinding.ensureInitialized();
  final apiService = ApiService();
  runApp(
    ChangeNotifierProvider(
      create: (_) => CloudProvider(apiService)..bootstrap(),
      child: const VaultCloudApp(),
    ),
  );
}

class VaultCloudApp extends StatelessWidget {
  const VaultCloudApp({super.key});

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      title: 'VaultCloud',
      debugShowCheckedModeBanner: false,
      theme: ThemeData(
        useMaterial3: true,
        brightness: Brightness.dark,
        scaffoldBackgroundColor: const Color(0xFF0B1020),
        colorScheme: const ColorScheme.dark(
          primary: Color(0xFF3B82F6),
          secondary: Color(0xFF38BDF8),
          surface: Color(0xFF16203A),
        ),
        cardTheme: CardThemeData(
          color: const Color(0xFF16203A),
          shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(16)),
          elevation: 0,
        ),
        inputDecorationTheme: InputDecorationTheme(
          filled: true,
          fillColor: const Color(0xFF121A30),
          border: OutlineInputBorder(
            borderRadius: BorderRadius.circular(12),
            borderSide: BorderSide(color: Colors.white.withAlpha(36)),
          ),
        ),
      ),
      home: Consumer<CloudProvider>(
        builder: (context, cloud, _) {
          if (!cloud.initialized) {
            return const Scaffold(
              body: Center(child: CircularProgressIndicator()),
            );
          }
          if (!cloud.hasServer || cloud.needsSetup) {
            return const ServerConnectScreen();
          }
          if (!cloud.isAuthenticated) {
            return const LoginScreen();
          }
          return const HomeShell();
        },
      ),
    );
  }
}
