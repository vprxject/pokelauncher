import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileOutputStream;
import java.io.PrintStream;
import java.lang.reflect.Constructor;
import java.lang.reflect.Field;
import java.lang.reflect.InvocationTargetException;
import java.lang.reflect.Method;
import java.lang.reflect.Modifier;
import java.util.ArrayList;
import java.util.List;
import java.util.ResourceBundle;

/**
 * Puente entre el Pokédex Launcher y el Universal Pokémon Randomizer (FVX/ZX).
 *
 * No depende de ninguna versión concreta en tiempo de compilación: todo se hace
 * por reflexión sobre la clase Settings del randomizer, así sigue funcionando
 * aunque actualices el randomizer.
 *
 * Uso (con UPR-FVX.jar en el classpath):
 *   PokedexRando settings  Clave=valor ...                 -> imprime la cadena de ajustes
 *   PokedexRando run <in> <out> <semilla|-> Clave=valor ...  -> randomiza con esas opciones
 *   PokedexRando runstring <in> <out> <semilla|-> <cadena>  -> randomiza con una cadena de ajustes
 *
 * Cada Clave es el nombre de un setter de Settings sin "set" (StartersMod, RandomizeWildPokemon...).
 * Valores: true/false, números o el nombre de la constante del enum (COMPLETELY_RANDOM...).
 */
public class PokedexRando {

    private static final String[] SETTINGS_CLASSES = {
            "com.uprfvx.random.Settings",       // FVX
            "com.dabomstew.pkrandom.Settings",  // ZX
    };
    private static final String[] CLI_CLASSES = {
            "com.uprfvx.random.cli.CliRandomizer",
            "com.dabomstew.pkrandom.cli.CliRandomizer",
    };

    public static void main(String[] args) throws Exception {
        if (args.length == 0) {
            System.err.println("Uso: PokedexRando settings|run|runstring ...");
            System.exit(2);
        }
        switch (args[0]) {
            case "settings": {
                Object settings = build(slice(args, 1));
                System.out.println(settings.toString());
                break;
            }
            case "run": {
                Object settings = build(slice(args, 4));
                String s = settings.toString();
                System.out.println("SETTINGS_STRING=" + s);
                System.exit(runCli(args[1], args[2], args[3], s));
                break;
            }
            case "runstring": {
                System.out.println("SETTINGS_STRING=" + args[4]);
                System.exit(runCli(args[1], args[2], args[3], args[4]));
                break;
            }
            default:
                System.err.println("Modo desconocido: " + args[0]);
                System.exit(2);
        }
    }

    private static String[] slice(String[] a, int from) {
        String[] out = new String[Math.max(0, a.length - from)];
        System.arraycopy(a, from, out, 0, out.length);
        return out;
    }

    private static Class<?> firstClass(String[] names) throws ClassNotFoundException {
        for (String n : names) {
            try {
                return Class.forName(n);
            } catch (ClassNotFoundException ignored) {
            }
        }
        throw new ClassNotFoundException("No encuentro el randomizer en el classpath (" + names[0] + ")");
    }

    static Object build(String[] pairs) throws Exception {
        Class<?> cls = firstClass(SETTINGS_CLASSES);
        Object settings = cls.getConstructor().newInstance();
        // Valores que la interfaz gráfica del randomizer siempre rellena y que el
        // constructor deja vacíos (si faltan, toString() falla).
        apply(cls, settings, "SelectedEXPCurve", "MEDIUM_FAST");
        apply(cls, settings, "RomName", "PokedexLauncher");
        List<String> problems = new ArrayList<>();
        for (String pair : pairs) {
            int eq = pair.indexOf('=');
            if (eq <= 0) {
                problems.add("Formato no válido: " + pair);
                continue;
            }
            String key = pair.substring(0, eq);
            String value = pair.substring(eq + 1);
            if (!apply(cls, settings, key, value)) {
                problems.add("Opción no reconocida: " + key + "=" + value);
            }
        }
        for (String p : problems) {
            System.out.println("AVISO: " + p);
        }
        return settings;
    }

    @SuppressWarnings({"unchecked", "rawtypes"})
    private static boolean apply(Class<?> cls, Object target, String key, String value) throws Exception {
        String name = "set" + key;
        for (Method m : cls.getMethods()) {
            if (!m.getName().equals(name) || m.getParameterCount() != 1 || m.isVarArgs()
                    || Modifier.isStatic(m.getModifiers())) {
                continue;
            }
            Class<?> t = m.getParameterTypes()[0];
            Object arg;
            try {
                if (t == String.class) {
                    arg = value;
                } else if (t == boolean.class || t == Boolean.class) {
                    arg = Boolean.parseBoolean(value);
                } else if (t == int.class || t == Integer.class) {
                    arg = Integer.parseInt(value);
                } else if (t == double.class || t == Double.class) {
                    arg = Double.parseDouble(value);
                } else if (t.isEnum()) {
                    arg = Enum.valueOf((Class<Enum>) t, value);
                } else {
                    continue;
                }
            } catch (IllegalArgumentException e) {
                continue;
            }
            m.invoke(target, arg);
            return true;
        }
        return false;
    }

    private static int runCli(String in, String out, String seed, String settingsString) throws Exception {
        try {
            return runDirect(in, out, seed, settingsString);
        } catch (ClassNotFoundException | NoSuchMethodException e) {
            // otra versión del randomizer: se usa su modo consola tal cual
        }
        Class<?> cli = firstClass(CLI_CLASSES);
        allowExtraMemory(cli);
        List<String> a = new ArrayList<>();
        a.add("-i"); a.add(in);
        a.add("-o"); a.add(out);
        a.add("-S"); a.add(settingsString);
        if (seed != null && !seed.equals("-") && !seed.isEmpty()) {
            a.add("-z"); a.add(seed);
        }
        a.add("-l");
        Method invoke = cli.getMethod("invoke", String[].class);

        Object result = invoke.invoke(null, (Object) a.toArray(new String[0]));
        return result instanceof Integer ? (Integer) result : 0;
    }

    /**
     * El modo consola del randomizer nunca marca que haya memoria extra (solo lo hace su
     * interfaz al arrancar con su launcher), así que los juegos de 3DS fallaban siempre con
     * EXTRA_MEMORY_NOT_AVAILABLE. Si Java tiene memoria de sobra (-Xmx), se lo decimos.
     */
    private static void allowExtraMemory(Class<?> cli) {
        long mb = Runtime.getRuntime().maxMemory() / (1024 * 1024);
        if (mb < 3500) {
            System.out.println("AVISO: Java solo tiene " + mb + " MB; los juegos de 3DS necesitan unos 4 GB.");
            return;
        }
        try {
            Field f = cli.getDeclaredField("romOpener");
            f.setAccessible(true);
            Object opener = f.get(null);
            opener.getClass().getMethod("setExtraMemoryAvailable", boolean.class).invoke(opener, true);
        } catch (ReflectiveOperationException | RuntimeException e) {
            // versiones del randomizer sin esta comprobación: no hace falta nada
        }
    }

    /**
     * Lo mismo que hace el modo consola de UPR-FVX, pero comprobando el resultado: la consola
     * dice «Randomized successfully!» aunque no haya podido guardar la ROM (el error se queda
     * dentro y no se ve). Aquí, si falla, se imprime el motivo y se devuelve 1.
     */
    private static int runDirect(String in, String out, String seed, String settingsString) throws Exception {
        Class<?> settingsCls = Class.forName("com.uprfvx.random.Settings");
        Class<?> openerCls = Class.forName("com.uprfvx.romio.romio.RomOpener");
        Class<?> handlerCls = Class.forName("com.uprfvx.romio.romhandlers.RomHandler");
        Class<?> cpgCls = Class.forName("com.uprfvx.romio.graphics.packs.CustomPlayerGraphics");
        Class<?> grCls = Class.forName("com.uprfvx.random.GameRandomizer");
        Constructor<?> grNew = grCls.getConstructor(settingsCls, cpgCls, handlerCls, ResourceBundle.class,
                boolean.class);
        Method randomize = grCls.getMethod("randomize", String.class, PrintStream.class, long.class);

        Object settings;
        try {
            settings = settingsCls.getMethod("fromString", String.class).invoke(null, settingsString);
        } catch (InvocationTargetException e) {
            System.out.println("ERROR: Invalid settings string.");
            return 1;
        }

        Object opener = openerCls.getConstructor().newInstance();
        long mb = Runtime.getRuntime().maxMemory() / (1024 * 1024);
        openerCls.getMethod("setExtraMemoryAvailable", boolean.class).invoke(opener, mb >= 3500);
        File inFile = new File(in);
        if (!inFile.canRead()) {
            System.out.println("ERROR: Could not read source ROM file");
            return 1;
        }
        Object opened = openerCls.getMethod("openRomFile", File.class).invoke(opener, inFile);
        if (!(Boolean) opened.getClass().getMethod("wasOpeningSuccessful").invoke(opened)) {
            Object fail = opened.getClass().getMethod("getFailType").invoke(opened);
            System.out.println("ERROR: Could not load " + inFile.getAbsolutePath() + "; " + fail);
            return 1;
        }
        Object handler = opened.getClass().getMethod("getRomHandler").invoke(opened);
        adaptToRom(settingsCls, settings, handlerCls, handler);

        File outFile = new File(out).getAbsoluteFile();
        File parent = outFile.getParentFile();
        if (parent != null && !parent.isDirectory() && !parent.mkdirs()) {
            System.out.println("ERROR: Destination ROM path not writable");
            return 1;
        }
        long seedValue;
        if (seed == null || seed.isEmpty() || seed.equals("-")) {
            seedValue = (Long) Class.forName("com.uprfvx.random.random.SeedPicker")
                    .getMethod("pickSeed").invoke(null);
        } else {
            seedValue = Long.parseLong(seed);
        }

        ResourceBundle bundle = ResourceBundle.getBundle("com/uprfvx/random/gui/Bundle");
        Object randomizer = grNew.newInstance(settings, null, handler, bundle, false);
        ByteArrayOutputStream logBytes = new ByteArrayOutputStream();
        PrintStream log = new PrintStream(logBytes, false, "UTF-8");
        Object results;
        try {
            results = randomize.invoke(randomizer, outFile.getAbsolutePath(), log, seedValue);
        } catch (InvocationTargetException e) {
            Throwable cause = e.getCause();
            System.out.println("ERROR: " + cause);
            cause.printStackTrace(System.out);
            return 1;
        }
        log.close();
        boolean saved = (Boolean) results.getClass().getMethod("wasSaveSuccessful").invoke(results);
        if (!saved) {
            Exception problem = (Exception) results.getClass().getMethod("getException").invoke(results);
            System.out.println("ERROR: Could not save ROM: " + problem);
            problem.printStackTrace(System.out);
            return 1;
        }
        if (!outFile.exists()) {
            System.out.println("ERROR: Could not save ROM: no se ha creado " + outFile.getName());
            return 1;
        }
        try (FileOutputStream fos = new FileOutputStream(outFile.getAbsolutePath() + ".log")) {
            fos.write(new byte[]{(byte) 0xEF, (byte) 0xBB, (byte) 0xBF});
            fos.write(logBytes.toByteArray());
        } catch (Exception e) {
            System.out.println("AVISO: no se pudo escribir el log.");
        }
        System.out.println("Randomized successfully!");
        return 0;
    }

    /**
     * Quita las opciones que este juego no admite, como hace la interfaz del randomizer
     * (en modo consola no se hace y, p. ej., los colores aleatorios rompían X/Y).
     */
    private static void adaptToRom(Class<?> settingsCls, Object settings, Class<?> handlerCls, Object handler) {
        try {
            settingsCls.getMethod("tweakForRom", handlerCls).invoke(settings, handler);
        } catch (ReflectiveOperationException | RuntimeException ignored) {
        }
        try {
            boolean palettes = (Boolean) handlerCls.getMethod("hasPokemonPaletteSupport").invoke(handler);
            Object mod = settingsCls.getMethod("getPokemonPalettesMod").invoke(settings);
            if (!palettes && mod != null && !"UNCHANGED".equals(mod.toString())) {
                Class<?> modCls = Class.forName("com.uprfvx.random.Settings$PokemonPalettesMod");
                @SuppressWarnings({"unchecked", "rawtypes"})
                Object unchanged = Enum.valueOf((Class<Enum>) modCls, "UNCHANGED");
                settingsCls.getMethod("setPokemonPalettesMod", modCls).invoke(settings, unchanged);
                System.out.println("AVISO: este juego no admite colores aleatorios de Pokémon; se ignora esa opción.");
            }
        } catch (ReflectiveOperationException | RuntimeException ignored) {
        }
    }
}
