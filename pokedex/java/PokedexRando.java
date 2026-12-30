import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileOutputStream;
import java.io.PrintStream;
import java.lang.reflect.Constructor;
import java.lang.reflect.Field;
import java.lang.reflect.InvocationHandler;
import java.lang.reflect.InvocationTargetException;
import java.lang.reflect.Method;
import java.lang.reflect.Modifier;
import java.lang.reflect.Proxy;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Iterator;
import java.util.List;
import java.util.NoSuchElementException;
import java.util.Random;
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
 *   PokedexRando edit <in> <out> <semilla> <rom de ahora> <cadena de la primera vez> Clave=valor ...
 *                 -> crea la ROM con otras opciones cambiando solo lo que toca, y dice qué cambia (ver Steps)
 *   PokedexRando editstring <in> <out> <semilla> <rom de ahora> <cadena de la primera vez> <cadena>
 *
 * Cada Clave es el nombre de un setter de Settings sin "set" (StartersMod, RandomizeWildPokemon...).
 * Valores: true/false, números o el nombre de la constante del enum (COMPLETELY_RANDOM...).
 *
 * Claves que no son un setter sencillo y se montan aquí:
 *   CustomStarters=1,4,0        iniciales por número de Pokédex (0 = al azar)
 *   LimitGens=1,3               solo Pokémon de esas generaciones
 *   BattleStyle=DOUBLE_BATTLE   tipo de todos los combates (o RANDOM)
 *   BossBattleStyle=...         lo mismo, solo contra bosses. El randomizer no sabe hacerlo: lo hace
 *                               el puente, y va detrás de la cadena de ajustes («...|boss=DOUBLE_BATTLE»)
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

    private static final String BOSS_MARK = "|boss=";
    private static String bossStyle = "";

    public static void main(String[] args) throws Exception {
        if (args.length == 0) {
            System.err.println("Uso: PokedexRando settings|run|runstring ...");
            System.exit(2);
        }
        switch (args[0]) {
            case "settings": {
                Object settings = build(slice(args, 1));
                System.out.println(settings + (bossStyle.isEmpty() ? "" : BOSS_MARK + bossStyle));
                break;
            }
            case "run": {
                Object settings = build(slice(args, 4));
                String s = settings + (bossStyle.isEmpty() ? "" : BOSS_MARK + bossStyle);
                System.out.println("SETTINGS_STRING=" + s);
                System.exit(runCli(args[1], args[2], args[3], s));
                break;
            }
            case "runstring": {
                System.out.println("SETTINGS_STRING=" + args[4]);
                System.exit(runCli(args[1], args[2], args[3], args[4]));
                break;
            }
            case "edit":
            case "editstring": {
                String s;
                if (args[0].equals("edit")) {
                    Object settings = build(slice(args, 6));
                    s = settings + (bossStyle.isEmpty() ? "" : BOSS_MARK + bossStyle);
                } else {
                    s = args[6];
                }
                System.out.println("SETTINGS_STRING=" + s);
                System.exit(edit(args[1], args[2], args[3], args[4], args[5], s));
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
            if (key.equals("BossBattleStyle")) {
                bossStyle = value;
            } else if (!special(cls, settings, key, value) && !apply(cls, settings, key, value)) {
                problems.add("Opción no reconocida: " + key + "=" + value);
            }
        }
        for (String p : problems) {
            System.out.println("AVISO: " + p);
        }
        return settings;
    }

    private static boolean special(Class<?> cls, Object settings, String key, String value) throws Exception {
        switch (key) {
            case "CustomStarters": {
                String[] parts = value.split(",");
                int[] picked = new int[3];
                for (int i = 0; i < 3; i++) {
                    picked[i] = Integer.parseInt(parts[i]);
                }
                cls.getMethod("setCustomStarters", int[].class).invoke(settings, (Object) picked);
                return true;
            }
            case "LimitGens": {
                int state = 0;                  // bit 0 = dejar también a sus familias: no
                for (String g : value.split(",")) {
                    state |= 1 << Integer.parseInt(g);
                }
                Class<?> limits = Class.forName("com.uprfvx.romio.gamedata.GenRestrictions");
                cls.getMethod("setCurrentRestrictions", limits).invoke(settings,
                        limits.getConstructor(int.class).newInstance(state));
                return apply(cls, settings, "LimitPokemon", "true");
            }
            case "BattleStyle": {
                Object style = battleStyle(value);
                cls.getMethod("setBattleStyle", style.getClass()).invoke(settings, style);
                return true;
            }
            default:
                return false;
        }
    }

    @SuppressWarnings({"unchecked", "rawtypes"})
    private static Object battleStyle(String value) throws Exception {
        Class<?> cls = Class.forName("com.uprfvx.romio.gamedata.BattleStyle");
        Class modCls = Class.forName(cls.getName() + "$Modification");
        Class styleCls = Class.forName(cls.getName() + "$Style");
        boolean random = value.equals("RANDOM");
        return cls.getConstructor(modCls, styleCls).newInstance(
                Enum.valueOf(modCls, random ? "RANDOM" : "SINGLE_STYLE"),
                Enum.valueOf(styleCls, random ? "SINGLE_BATTLE" : value));
    }

    /**
     * «Tipo de combate», solo contra bosses. Hace lo mismo que TrainerPokemonRandomizer.modifyBattleStyle,
     * que no deja elegir a quién, y antes que él: los Pokémon que se añaden aquí se mezclan luego.
     */
    private static void applyBossStyle(Class<?> handlerCls, Object handler, String style, long seed) throws Exception {
        Class<?> trainerCls = Class.forName("com.uprfvx.romio.gamedata.Trainer");
        Class<?> pokeCls = Class.forName("com.uprfvx.romio.gamedata.TrainerPokemon");
        int gen = (Integer) handlerCls.getMethod("generationOfPokemon").invoke(handler);
        if (gen < 3) {
            System.out.println("AVISO: este juego solo tiene combates individuales; se ignora el tipo de combate.");
            return;
        }
        boolean multi = gen == 5 || gen == 6;
        if (!multi && (style.startsWith("TRIPLE") || style.startsWith("ROTATION"))) {
            System.out.println("AVISO: este juego no tiene combates triples ni rotatorios; se ignora esa opción.");
            return;
        }
        String[] any = multi
                ? new String[]{"SINGLE_BATTLE", "DOUBLE_BATTLE", "TRIPLE_BATTLE", "ROTATION_BATTLE"}
                : new String[]{"SINGLE_BATTLE", "DOUBLE_BATTLE"};
        Random rng = new Random(seed);
        int changed = 0;
        for (Object t : (List<?>) handlerCls.getMethod("getTrainers").invoke(handler)) {
            if (!isBoss(trainerCls, t) || (Boolean) trainerCls.getMethod("shouldNotGetBuffs").invoke(t)
                    || trainerCls.getMethod("getMultiBattleStatus").invoke(t).toString().equals("ALWAYS")) {
                continue;
            }
            @SuppressWarnings("unchecked")
            List<Object> team = (List<Object>) trainerCls.getMethod("getPokemon").invoke(t);
            if (team.isEmpty()) {
                continue;
            }
            Object mine = battleStyle(style.equals("RANDOM") ? any[rng.nextInt(any.length)] : style);
            int need = (Integer) mine.getClass().getMethod("getRequiredPokemonCount").invoke(mine);
            while (team.size() < need) {
                team.add(pokeCls.getConstructor(pokeCls).newInstance(team.get(0)));
            }
            trainerCls.getMethod("setCurrBattleStyle", mine.getClass()).invoke(t, mine);
            trainerCls.getMethod("setForcedDoubleBattle", boolean.class).invoke(t, true);
            changed++;
        }
        handlerCls.getMethod("makeDoubleBattleModePossible").invoke(handler);
        System.out.println("Combates contra bosses cambiados: " + changed);
    }

    private static boolean isBoss(Class<?> trainerCls, Object trainer) throws Exception {
        return (Boolean) trainerCls.getMethod("isBoss").invoke(trainer)
                || (Boolean) trainerCls.getMethod("isImportant").invoke(trainer);
    }

    /**
     * En 1.ª y 2.ª el randomizer no marca como importantes a los jefes del Team Rocket. Se marcan igual
     * que en sus remakes (el grupo, que es lo que usan las temáticas de tipo, no cambia).
     */
    private static void markTeamBosses(Class<?> handlerCls, Object handler) throws Exception {
        if ((Integer) handlerCls.getMethod("generationOfPokemon").invoke(handler) > 2) {
            return;
        }
        Class<?> trainerCls = Class.forName("com.uprfvx.romio.gamedata.Trainer");
        for (Object t : (List<?>) handlerCls.getMethod("getTrainers").invoke(handler)) {
            String tag = (String) trainerCls.getMethod("getTag").invoke(t);
            if (tag != null && tag.matches("GIO\\d|THEMED:(JESSIE&JAMES|ARIANA|PETREL|PROTON)")) {
                trainerCls.getMethod("setTag", String.class).invoke(t, tag + "-STRONG");
            }
        }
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
        return runDirect(in, out, seed, settingsString, null);
    }

    private static int runDirect(String in, String out, String seed, String settingsString, Steps steps)
            throws Exception {
        Class<?> settingsCls = Class.forName("com.uprfvx.random.Settings");
        Class<?> openerCls = Class.forName("com.uprfvx.romio.romio.RomOpener");
        Class<?> handlerCls = Class.forName("com.uprfvx.romio.romhandlers.RomHandler");
        Class<?> cpgCls = Class.forName("com.uprfvx.romio.graphics.packs.CustomPlayerGraphics");
        Class<?> grCls = Class.forName("com.uprfvx.random.GameRandomizer");
        Constructor<?> grNew = grCls.getConstructor(settingsCls, cpgCls, handlerCls, ResourceBundle.class,
                boolean.class);
        Method randomize = grCls.getMethod("randomize", String.class, PrintStream.class, long.class);

        String boss = "";
        int mark = settingsString.indexOf(BOSS_MARK);
        if (mark >= 0) {
            boss = settingsString.substring(mark + BOSS_MARK.length()).trim();
            settingsString = settingsString.substring(0, mark);
            if (!boss.matches("SINGLE_BATTLE|DOUBLE_BATTLE|TRIPLE_BATTLE|ROTATION_BATTLE|RANDOM")) {
                System.out.println("ERROR: Invalid settings string.");
                return 1;
            }
        }
        Object settings;
        try {
            settings = settingsCls.getMethod("fromString", String.class).invoke(null, settingsString);
        } catch (InvocationTargetException e) {
            System.out.println("ERROR: Invalid settings string.");
            return 1;
        }

        Object handler = open(openerCls, in);
        if (handler == null) {
            return 1;
        }
        adaptToRom(settingsCls, settings, handlerCls, handler);
        markTeamBosses(handlerCls, handler);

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

        if (!boss.isEmpty()) {
            applyBossStyle(handlerCls, handler, boss, seedValue);
        }

        ResourceBundle bundle = ResourceBundle.getBundle("com/uprfvx/random/gui/Bundle");
        Object target = fixTMs(handlerCls, fixFieldItems(handlerCls, handler));
        boolean rehearsal = steps != null && !steps.replay;
        if (rehearsal) {
            target = withoutSaving(handlerCls, target, steps);
            if ((Boolean) get(settings, "isMakeEvolutionsEasier")) {
                steps.wildAtRandom = (Boolean) get(settings, "isRandomizeWildPokemon");
            }
            if (!get(settings, "getAbilitiesMod").toString().equals("UNCHANGED")) {
                steps.battleStyle = get(settings, "getBattleStyle");
            }
        } else if (steps != null && steps.wildAtRandom != null) {
            target = sameEvolutions(handlerCls, target, steps.wildAtRandom);
        }
        Object randomizer = grNew.newInstance(settings, null, target, bundle, false);
        if (steps != null) {
            steps.install(randomizer, seedValue);
            if (steps.replay && steps.battleStyle != null) {
                // Qué habilidades son malas depende de si hay combates dobles: se decide como la primera vez, para que
                // cambiar los combates no cambie las habilidades de los que ya tienes
                Object same = settingsCls.getMethod("fromString", String.class).invoke(null, settings.toString());
                settingsCls.getMethod("setBattleStyle", steps.battleStyle.getClass()).invoke(same, steps.battleStyle);
                Object abilities = find(grCls, "speciesAbilityRandomizer").get(randomizer);
                find(abilities.getClass(), "settings").set(abilities, same);
            }
        }
        ByteArrayOutputStream logBytes = new ByteArrayOutputStream();
        PrintStream log = new PrintStream(logBytes, false, "UTF-8");
        Object results;
        watch(Thread.currentThread());
        try {
            results = randomize.invoke(randomizer, outFile.getAbsolutePath(), log, seedValue);
        } catch (InvocationTargetException e) {
            Throwable cause = e.getCause();
            System.out.println("ERROR: " + cause);
            cause.printStackTrace(System.out);
            return 1;
        }
        log.close();
        if (rehearsal && steps.finished) {
            return 0;
        }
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

    private static Object open(Class<?> openerCls, String path) throws Exception {
        Object opener = openerCls.getConstructor().newInstance();
        long mb = Runtime.getRuntime().maxMemory() / (1024 * 1024);
        openerCls.getMethod("setExtraMemoryAvailable", boolean.class).invoke(opener, mb >= 3500);
        File file = new File(path);
        if (!file.canRead()) {
            System.out.println("ERROR: Could not read source ROM file");
            return null;
        }
        Object opened = openerCls.getMethod("openRomFile", File.class).invoke(opener, file);
        if (!(Boolean) opened.getClass().getMethod("wasOpeningSuccessful").invoke(opened)) {
            Object fail = opened.getClass().getMethod("getFailType").invoke(opened);
            System.out.println("ERROR: Could not load " + file.getAbsolutePath() + "; " + fail);
            return null;
        }
        return opened.getClass().getMethod("getRomHandler").invoke(opened);
    }

    // --- editar una ROM ya creada -----------------------------------------------------------------------------
    /**
     * Repite en memoria la primera randomización para saber por dónde iba el azar al empezar cada paso, y crea la
     * ROM nueva empezando cada paso en el mismo punto. Así un paso con las mismas opciones sale igual aunque se
     * hayan tocado otras. Al final compara la ROM de ahora con la nueva y lo cuenta.
     */
    private static int edit(String in, String out, String seed, String current, String first, String settingsString)
            throws Exception {
        Steps steps = new Steps();
        if (!first.isEmpty()) {
            System.out.println("Repitiendo la primera randomización para no cambiar lo que no has tocado...");
            int code = runDirect(in, out, seed, first, steps);
            if (code != 0) {
                return code;
            }
        }
        steps.replay = true;
        int code = runDirect(in, out, seed, settingsString, steps);
        if (code == 0) {
            System.out.println("Comparando con la ROM de ahora...");
            try {
                compare(current, out);
            } catch (Exception | LinkageError e) {          // sin la lista, el launcher avisa de que no lo sabe
                System.out.println("AVISO: no se han podido comparar: " + e);
            }
        }
        return code;
    }

    private static Object withoutSaving(Class<?> handlerCls, Object target, Steps steps) {
        InvocationHandler calls = (proxy, method, args) -> {
            if (method.getName().equals("saveRom")) {
                steps.finished = true;
                return true;
            }
            try {
                return method.invoke(target, args);
            } catch (InvocationTargetException e) {
                throw e.getCause();
            }
        };
        return Proxy.newProxyInstance(handlerCls.getClassLoader(), new Class<?>[]{handlerCls}, calls);
    }

    /**
     * «Evoluciones más fáciles» quita además la que pide llevar a otro Pokémon (Mantyke) solo si los salvajes van al
     * azar. Al editar se decide como la primera vez: tocar los salvajes no cambia cómo evolucionan los que ya tienes.
     */
    private static Object sameEvolutions(Class<?> handlerCls, Object target, boolean wildAtRandom) {
        InvocationHandler calls = (proxy, method, args) -> {
            if (method.getName().equals("makeEvolutionsEasier")) {
                args[0] = wildAtRandom;
            }
            try {
                return method.invoke(target, args);
            } catch (InvocationTargetException e) {
                throw e.getCause();
            }
        };
        return Proxy.newProxyInstance(handlerCls.getClassLoader(), new Class<?>[]{handlerCls}, calls);
    }

    /**
     * El azar del randomizer, que es uno solo para todos los pasos, sabiendo en qué paso se está.
     * Sin `replay` da los mismos números que el suyo y apunta por dónde iba al empezar cada paso. Con `replay`,
     * cada paso empieza donde empezó la otra vez; uno que entonces no estaba, en un punto que sale de la semilla.
     */
    static final class Steps {
        final java.util.Map<String, Long> starts = new java.util.HashMap<>();
        boolean replay;
        boolean finished;
        Object battleStyle;             // la primera vez, si cambiaba las habilidades
        Boolean wildAtRandom;           // la primera vez, si llevaba «evoluciones más fáciles»

        /** Cambia el azar de cada pieza del randomizer por el nuestro. */
        void install(Object randomizer, long seed) throws Exception {
            Class<?> base = Class.forName("com.uprfvx.random.randomizers.Randomizer");
            Field random = base.getDeclaredField("random");
            random.setAccessible(true);
            java.util.Map<Object, Stream> ours = new java.util.IdentityHashMap<>();
            for (Field f : randomizer.getClass().getDeclaredFields()) {
                f.setAccessible(true);
                Object piece = Modifier.isStatic(f.getModifiers()) ? null : f.get(randomizer);
                if (!base.isInstance(piece)) {
                    continue;
                }
                Object was = random.get(piece);
                if (!(was instanceof Stream)) {
                    if (!ours.containsKey(was)) {
                        ours.put(was, new Stream(this, "azar" + ours.size(), seed));
                    }
                    random.set(piece, ours.get(was));
                }
            }
            if (ours.isEmpty()) {
                throw new NoSuchMethodException("randomizers");      // otra versión del randomizer
            }
        }
    }

    /** Igual que java.util.Random (mismos números con la misma semilla), pero se puede mirar y mover. */
    static final class Stream extends Random {
        private static final long serialVersionUID = 1L;
        private static final long MULTIPLIER = 0x5DEECE66DL;
        private static final long MASK = (1L << 48) - 1;
        private static final StackWalker WALKER = StackWalker.getInstance();
        private final transient Steps steps;
        private final String name;
        private final long first;
        private final transient java.util.Map<String, Integer> times = new java.util.HashMap<>();
        private long at;
        private String step = "";

        Stream(Steps steps, String name, long seed) {
            super(seed);
            this.steps = steps;
            this.name = name;
            this.first = seed;
            this.at = (seed ^ MULTIPLIER) & MASK;
        }

        @Override
        protected int next(int bits) {
            String now = current();
            if (!now.equals(step)) {
                step = now;
                String key = name + ":" + now + ":" + times.merge(now, 1, Integer::sum);
                if (steps.replay) {
                    Long start = steps.starts.get(key);
                    at = start != null ? start : ((first * 31 + key.hashCode()) * MULTIPLIER ^ MULTIPLIER) & MASK;
                } else {
                    steps.starts.put(key, at);
                }
            }
            at = (at * MULTIPLIER + 0xBL) & MASK;
            return (int) (at >>> (48 - bits));
        }

        /** El método de la pieza al que ha llamado GameRandomizer, como «MoveDataRandomizer.randomizeMovePowers». */
        private static String current() {
            return WALKER.walk(frames -> {
                String last = "";
                for (Iterator<StackWalker.StackFrame> it = frames.iterator(); it.hasNext(); ) {
                    StackWalker.StackFrame f = it.next();
                    if (f.getClassName().equals("com.uprfvx.random.GameRandomizer")) {
                        return last;
                    }
                    last = f.getClassName() + "." + f.getMethodName();
                }
                return last;
            });
        }
    }

    // Lo que se compara entre dos ROMs: (nombre, cómo se lee). Los nombres los traduce el launcher (rando_edit.py).
    private static void compare(String before, String after) throws Exception {
        Class<?> openerCls = Class.forName("com.uprfvx.romio.romio.RomOpener");
        java.util.Map<String, List<String>> a = contents(open(openerCls, before));
        java.util.Map<String, List<String>> b = contents(open(openerCls, after));
        StringBuilder line = new StringBuilder();
        for (String key : b.keySet()) {
            List<String> x = a.get(key);
            List<String> y = b.get(key);
            int changed = 0;
            if (x == null || y == null || x == UNREADABLE || y == UNREADABLE) {
                changed = x == y && x != UNREADABLE ? 0 : -1;
            } else {
                for (int i = 0; i < Math.max(x.size(), y.size()); i++) {
                    if (i >= x.size() || i >= y.size() || !x.get(i).equals(y.get(i))) {
                        changed++;
                    }
                }
            }
            if (changed != 0) {
                line.append(line.length() == 0 ? "" : ",").append(key).append(':').append(changed);
            }
        }
        System.out.println("CHANGES=" + line);
    }

    /** Una parte que el juego tiene, pero que no se ha podido leer: el launcher lo dice, no la da por igual. */
    private static final List<String> UNREADABLE = new ArrayList<>();

    private interface Reader {
        void read(List<String> out) throws Exception;
    }

    private static java.util.Map<String, List<String>> contents(Object rom) throws Exception {
        java.util.Map<String, List<String>> all = new java.util.LinkedHashMap<>();
        if (rom == null) {
            throw new IllegalStateException("no se ha podido volver a leer la ROM");
        }
        List<?> species = (List<?>) get(rom, "getSpeciesInclFormes");
        boolean tutors = (Boolean) get(rom, "hasMoveTutors");      // en X e Y no hay, y leerlos falla
        add(all, "stats", out -> each(species, out, "getBaseStats"));
        add(all, "types", out -> each(species, out, "getPrimaryType:false", "getSecondaryType:false"));
        add(all, "abilities", out -> each(species, out, "getAbility1", "getAbility2", "getAbility3"));
        add(all, "curve", out -> each(species, out, "getGrowthCurve"));
        add(all, "evolutions", out -> {
            for (Object s : species) {
                StringBuilder one = new StringBuilder();
                for (Object e : s == null ? List.of() : (List<?>) get(s, "getEvolutionsFrom")) {
                    one.append(id(get(e, "getTo"))).append(get(e, "getType")).append(get(e, "getExtraInfo")).append(';');
                }
                out.add(one.toString());
            }
        });
        add(all, "learnsets", out -> map(get(rom, "getMovesLearnt"), out));
        add(all, "eggs", out -> map(get(rom, "getEggMoves"), out));
        add(all, "moves", out -> {
            for (Object m : (List<?>) get(rom, "getMoves")) {
                out.add(m == null ? "" : field(m, "power") + "/" + field(m, "hitratio") + "/" + field(m, "pp") + "/"
                        + field(m, "type") + "/" + field(m, "category"));
            }
        });
        add(all, "chart", out -> out.add(String.valueOf(call(get(rom, "getTypeTable"), "toBigString"))));
        add(all, "tmcompat", out -> map(get(rom, "getTMHMCompatibility"), out));
        add(all, "tutorcompat", out -> map(tutors ? get(rom, "getMoveTutorCompatibility") : null, out));
        add(all, "palettes", out -> {
            if (!(Boolean) get(rom, "hasPokemonPaletteSupport")) {
                return;
            }
            rom.getClass().getMethod("loadPokemonPalettes").invoke(rom);
            for (Object s : species) {
                for (String which : new String[]{"getNormalPalette", "getShinyPalette"}) {
                    Object palette = s == null ? null : get(s, which);
                    out.add(palette == null ? "" : Arrays.toString((byte[]) get(palette, "toBytes")));
                }
            }
        });
        add(all, "tms", out -> list(get(rom, "getTMMoves"), out));
        add(all, "tutors", out -> list(tutors ? get(rom, "getMoveTutorMoves") : null, out));
        add(all, "catch", out -> each(species, out, "getCatchRate"));
        add(all, "starters", out -> each((List<?>) get(rom, "getStarters"), out, "getNumber"));
        add(all, "wild", out -> {
            Method m = rom.getClass().getMethod("getEncounters", boolean.class);
            Object areas;
            try {
                areas = m.invoke(rom, true);
            } catch (InvocationTargetException e) {     // en la 5.ª falla con las estaciones
                System.out.println("AVISO: salvajes, sin estaciones: " + e.getCause());
                areas = m.invoke(rom, false);
            }
            for (Object area : (List<?>) areas) {
                each((List<?>) area, out, "getSpecies", "getLevel", "getMaxLevel");
            }
        });
        add(all, "helditems", out -> each(species, out, "getGuaranteedHeldItem", "getCommonHeldItem", "getRareHeldItem"));
        add(all, "trainers", out -> {
            for (Object t : (List<?>) get(rom, "getTrainers")) {
                List<String> team = new ArrayList<>();
                each((List<?>) get(t, "getPokemon"), team, "getSpecies", "getLevel", "getMoves", "getHeldItem",
                        "getAbilitySlot", "getIVs");
                out.add(get(t, "getName") + "/" + get(t, "isForcedDoubleBattle") + "/" + team);
            }
        });
        add(all, "statics", out -> each((List<?>) get(rom, "getStaticPokemon"), out, "getSpecies", "getLevel"));
        add(all, "totems", out -> each((List<?>) get(rom, "getTotemPokemon"), out, "getSpecies", "getLevel"));
        add(all, "trades", out -> each((List<?>) get(rom, "getInGameTrades"), out, "getRequestedSpecies",
                "getGivenSpecies"));
        add(all, "items", out -> list(get(rom, "getFieldItems"), out));
        add(all, "shops", out -> {
            for (Object s : (List<?>) get(rom, "getShops")) {
                out.add(s == null ? "" : String.valueOf(get(s, "getItems")));
            }
        });
        add(all, "pickup", out -> list(get(rom, "getPickupItems"), out));
        return all;
    }

    private static void add(java.util.Map<String, List<String>> all, String key, Reader reader) {
        List<String> out = new ArrayList<>();
        try {
            reader.read(out);
        } catch (InvocationTargetException e) {
            boolean none = e.getCause() instanceof UnsupportedOperationException;
            if (!none) {
                System.out.println("AVISO: no se ha podido leer " + key + ": " + e.getCause());
            }
            out = none ? null : UNREADABLE;
        } catch (Exception | LinkageError e) {
            out = null;                             // este juego no lo tiene
        }
        all.put(key, out);
    }

    private static Object get(Object target, String name) throws Exception {
        return name.endsWith(":false")
                ? target.getClass().getMethod(name.substring(0, name.length() - 6), boolean.class).invoke(target, false)
                : target.getClass().getMethod(name).invoke(target);
    }

    private static Object call(Object target, String name) throws Exception {
        return target == null ? null : get(target, name);
    }

    private static Object field(Object target, String name) throws Exception {
        return target.getClass().getField(name).get(target);
    }

    /** Un Pokémon, por su número: el nombre puede cambiar entre dos ROMs. */
    private static String id(Object value) throws Exception {
        if (value == null) {
            return "-";
        }
        if (value instanceof int[]) {
            return Arrays.toString((int[]) value);
        }
        if (value instanceof boolean[]) {
            return Arrays.toString((boolean[]) value);
        }
        return value.getClass().getSimpleName().equals("Species") ? "#" + get(value, "getNumber") : value.toString();
    }

    private static void each(List<?> things, List<String> out, String... getters) throws Exception {
        for (Object t : things) {
            StringBuilder one = new StringBuilder();
            for (String g : getters) {
                one.append(t == null ? "" : id(get(t, g))).append('/');
            }
            out.add(one.toString());
        }
    }

    private static void list(Object things, List<String> out) throws Exception {
        for (Object t : (List<?>) things) {
            out.add(id(t));
        }
    }

    private static void map(Object things, List<String> out) throws Exception {
        java.util.TreeMap<String, String> sorted = new java.util.TreeMap<>();
        for (java.util.Map.Entry<?, ?> e : ((java.util.Map<?, ?>) things).entrySet()) {
            sorted.put(id(e.getKey()), id(e.getValue()));
        }
        for (java.util.Map.Entry<String, String> e : sorted.entrySet()) {
            out.add(e.getKey() + "=" + e.getValue());
        }
    }

    /**
     * Con algunas mezclas el randomizer se queda dando vueltas para siempre (p. ej. un triángulo de tipos sin
     * Pokémon). Si un mismo paso no acaba en 90 segundos se para, y se imprime dónde estaba como si fuera un error.
     */
    private static void watch(Thread main) {
        Thread guard = new Thread(() -> {
            String step = "";
            long since = System.nanoTime();
            while (true) {
                try {
                    Thread.sleep(1000);
                } catch (InterruptedException e) {
                    return;
                }
                StackTraceElement[] stack = main.getStackTrace();
                String now = "";
                for (StackTraceElement at : stack) {
                    if (at.getClassName().startsWith("com.uprfvx.random.randomizers.")) {
                        now = at.getClassName() + at.getMethodName();     // el último es el paso entero
                    }
                }
                if (!now.equals(step)) {
                    step = now;
                    since = System.nanoTime();
                } else if (!now.isEmpty() && System.nanoTime() - since > 90_000_000_000L) {
                    System.out.println("ERROR: RandomizationException: sin salida con estas opciones");
                    for (StackTraceElement at : stack) {
                        System.out.println("\tat " + at);
                    }
                    System.out.flush();
                    System.exit(1);
                }
            }
        }, "vigilante");
        guard.setDaemon(true);
        guard.start();
    }

    /**
     * En HeartGold y SoulSilver el randomizer busca la lista de MT por los bytes que lleva delante (objetos 30 y
     * 50, Agua Fresca y Caramelo Raro). Si una tienda al azar los vende seguidos, los encuentra dos veces, dice que
     * no hay lista y falla al acabar. Las tiendas van después de las MT, así que vale la última que leyó.
     */
    private static Object fixTMs(Class<?> handlerCls, Object handler) throws Exception {
        if ((Integer) handlerCls.getMethod("generationOfPokemon").invoke(handler) != 4) {
            return handler;
        }
        java.util.Map<String, Object> last = new java.util.HashMap<>();
        for (String name : new String[]{"getTMMoves", "getHMMoves"}) {
            last.put(name, handlerCls.getMethod(name).invoke(handler));
        }
        InvocationHandler calls = (proxy, method, args) -> {
            try {
                Object result = method.invoke(handler, args);
                if (!last.containsKey(method.getName())) {
                    return result;
                }
                if (result != null) {
                    last.put(method.getName(), result);
                }
                return last.get(method.getName());
            } catch (InvocationTargetException e) {
                throw e.getCause();
            }
        };
        return Proxy.newProxyInstance(handlerCls.getClassLoader(), new Class<?>[]{handlerCls}, calls);
    }

    /**
     * UPR FVX 1.6.4 no puede repartir los objetos del suelo en 6.ª: al leer deja fuera las pociones sin
     * usar del final de la lista (207 objetos en X/Y, 240 en ROZA), pero al guardar las espera y falla
     * con NoSuchElementException. Si pasa, se vuelven a poner en su sitio y se guarda otra vez.
     * En la 1.6.3, o cuando lo arreglen, guarda a la primera y esto no hace nada.
     */
    private static Object fixFieldItems(Class<?> handlerCls, Object handler) throws Exception {
        if ((Integer) handlerCls.getMethod("generationOfPokemon").invoke(handler) != 6) {
            return handler;
        }
        InvocationHandler calls = (proxy, method, args) -> {
            List<Integer> before = null;
            try {
                if (method.getName().equals("setFieldItems")) {
                    before = fieldItemIds(handler);
                }
                return method.invoke(handler, args);
            } catch (InvocationTargetException e) {
                if (before == null || !(e.getCause() instanceof NoSuchElementException)) {
                    throw e.getCause();
                }
                saveFieldItems(handler, before, (List<?>) args[0]);
                return null;
            }
        };
        return Proxy.newProxyInstance(handlerCls.getClassLoader(), new Class<?>[]{handlerCls}, calls);
    }

    @SuppressWarnings("unchecked")
    private static List<Integer> fieldItemIds(Object handler) throws Exception {
        return (List<Integer>) handler.getClass().getMethod("getFieldItemIds").invoke(handler);
    }

    private static void saveFieldItems(Object handler, List<Integer> ids, List<?> chosen) throws Exception {
        Class<?> cls = handler.getClass();
        // Lo mismo que setFieldItems: los objetos clave se quedan donde están
        List<?> all = (List<?>) cls.getMethod("getItems").invoke(handler);
        Iterator<?> next = chosen.iterator();
        List<Integer> out = new ArrayList<>();
        for (int id : ids) {
            Object item = all.get(id);
            if ((Boolean) item.getClass().getMethod("isAllowed").invoke(item)) {
                item = next.next();
                id = (Integer) item.getClass().getMethod("getId").invoke(item);
            }
            out.add(id);
        }
        // Las que faltan van detrás de los objetos normales y antes de los escondidos
        Object entry = find(cls, "romEntry").get(handler);
        Method number = entry.getClass().getMethod("getIntValue", String.class);
        int offset = (Integer) number.invoke(entry, "FieldItemsOffset");
        Method read = method(cls, "readGARC", String.class, boolean.class);
        Object scripts = read.invoke(handler, entry.getClass().getMethod("getFile", String.class)
                .invoke(entry, "Scripts"), true);
        byte[] script = (byte[]) scripts.getClass().getMethod("getFile", int.class)
                .invoke(scripts, number.invoke(entry, "FieldItemsScriptNumber"));
        Object amx = Class.forName("com.uprfvx.romio.ctr.AMX").getConstructor(byte[].class).newInstance((Object) script);
        byte[] data = (byte[]) amx.getClass().getField("decData").get(amx);
        Class<?> constants = Class.forName("com.uprfvx.romio.constants.Gen6Constants");
        int known = (Integer) constants.getMethod("getFieldItemCount", int.class)
                .invoke(null, entry.getClass().getMethod("getRomType").invoke(entry));
        int at = known;
        for (int pos = offset + known * 12; pos < data.length; pos += 12) {
            out.add(at++, (data[pos] & 0xFF) | (data[pos + 1] & 0xFF) << 8);
        }
        cls.getMethod("setFieldItemIds", List.class).invoke(handler, out);
    }

    private static Field find(Class<?> cls, String name) throws NoSuchFieldException {
        for (Class<?> c = cls; c != null; c = c.getSuperclass()) {
            for (Field f : c.getDeclaredFields()) {
                if (f.getName().equals(name)) {
                    f.setAccessible(true);
                    return f;
                }
            }
        }
        throw new NoSuchFieldException(name);
    }

    private static Method method(Class<?> cls, String name, Class<?>... types) throws NoSuchMethodException {
        for (Class<?> c = cls; c != null; c = c.getSuperclass()) {
            try {
                Method m = c.getDeclaredMethod(name, types);
                m.setAccessible(true);
                return m;
            } catch (NoSuchMethodException ignored) {
            }
        }
        throw new NoSuchMethodException(name);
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
