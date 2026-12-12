"""The Unity side of Export to Unity (unityexport.py): C# written next to the level data.
The editor script builds the scene when Unity imports a <level>.satcom.json (only when the
scene is not there yet; Tools > Satcom > Rebuild scene builds it again)."""
import os

RUNTIME_ASMDEF = """{
    "name": "Satcom.Runtime",
    "rootNamespace": "Satcom",
    "references": [],
    "autoReferenced": true
}
"""

EDITOR_ASMDEF = """{
    "name": "Satcom.Editor",
    "rootNamespace": "Satcom.EditorTools",
    "references": ["Satcom.Runtime", "Unity.Splines", "Unity.Mathematics"],
    "includePlatforms": ["Editor"],
    "autoReferenced": false,
    "versionDefines": [
        { "name": "com.unity.splines", "expression": "2.0.0", "define": "SATCOM_SPLINES" }
    ]
}
"""

SATCOM_OBJECT = r"""using UnityEngine;

namespace Satcom
{
    /// <summary>What Satcom knew about this object: its kind (AI, Target, Waypoint...) and
    /// its fields from the level's OBJECTS file, as key/value pairs.</summary>
    public class SatcomObject : MonoBehaviour
    {
        public string kind;
        public string[] keys = new string[0];
        public string[] values = new string[0];

        public string Get(string key)
        {
            for (int i = 0; i < keys.Length && i < values.Length; i++)
                if (keys[i] == key) return values[i];
            return null;
        }
    }
}
"""

UV_SCROLL = r"""using UnityEngine;

namespace Satcom
{
    /// <summary>Moves a material's texture as the game does (waterfalls, fountains): texture
    /// widths per second.</summary>
    public class SatcomUVScroll : MonoBehaviour
    {
        public int materialIndex;
        public Vector2 speed;
        Material mat;

        void Start()
        {
            var r = GetComponent<Renderer>();
            if (r != null && materialIndex < r.sharedMaterials.Length) mat = r.materials[materialIndex];
        }

        void Update()
        {
            if (mat != null) mat.mainTextureOffset += speed * Time.deltaTime;
        }
    }
}
"""

BUILDER = r"""// Builds a Unity scene from a level exported by Satcom (Levels > 3D > Export to Unity).
// It runs by itself when Unity imports a new <level>.satcom.json; Tools > Satcom > Rebuild
// scene builds the selected (or every) exported level again, replacing its scene.
using System;
using System.Collections.Generic;
using System.IO;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.Rendering;
#if SATCOM_SPLINES
using Unity.Mathematics;
using UnityEngine.Splines;
#endif

namespace Satcom.EditorTools
{
    [Serializable] public class SMat { public string name; public string texture; public string alpha; public bool invisible; public float[] scroll; }
    [Serializable] public class SMesh { public string name; public string file; public int[] materials; public bool collider; }
    [Serializable] public class SComp
    {
        public string type; public float[] size; public bool trigger; public float radius;
        public string clip; public float volume = 1f; public float pitch = 1f; public float spatial = 1f; public float maxDistance = 100f;
        public string preset; public int reverb; public float scale = 1f;
    }
    [Serializable] public class SObj
    {
        public string name; public string parent; public string kind; public string tag;
        public float[] pos; public float[] rot; public float[] scale;
        public int mesh = -1; public int[] models; public bool isStatic; public bool sky;
        public string[] keys; public string[] values; public SComp[] components;
    }
    [Serializable] public class SLine { public string name; public bool road; public float[] points; }
    [Serializable] public class SPrefab { public string name; public SObj[] items; }
    [Serializable] public class SSun { public float[] direction; public float[] ambient; public float[] diffuse; }
    [Serializable] public class SScene
    {
        public int version; public string level; public string pipeline; public bool hasSun; public SSun sun;
        public SMat[] materials; public SMesh[] meshes; public SObj[] objects; public SLine[] ai_lines; public SPrefab[] prefabs;
    }

    public class SatcomImport : AssetPostprocessor
    {
        static void OnPostprocessAllAssets(string[] imported, string[] deleted, string[] moved, string[] movedFrom)
        {
            foreach (var p in imported)
            {
                if (!p.EndsWith(".satcom.json", StringComparison.OrdinalIgnoreCase)) continue;
                string scene = SatcomSceneBuilder.ScenePath(p);
                if (File.Exists(scene)) continue;              // built already: keep the user's changes
                string path = p;
                EditorApplication.delayCall += () => SatcomSceneBuilder.Build(path);
            }
        }
    }

    [InitializeOnLoad]
    public static class SatcomSceneBuilder
    {
        const string Pending = "Satcom.PendingBuild";
        const string AskedSplines = "Satcom.AskedSplines";

        static SatcomSceneBuilder()
        {
            string p = SessionState.GetString(Pending, "");
            if (p != "") { SessionState.EraseString(Pending); EditorApplication.delayCall += () => Build(p); }
        }

        public static string ScenePath(string json)
        {
            string dir = Path.GetDirectoryName(json).Replace('\\', '/');
            string name = Path.GetFileName(json);
            name = name.Substring(0, name.Length - ".satcom.json".Length);
            return dir + "/" + name + ".unity";
        }

        [MenuItem("Tools/Satcom/Rebuild scene")]
        static void RebuildMenu()
        {
            var paths = new List<string>();
            foreach (var o in Selection.objects)
            {
                string p = AssetDatabase.GetAssetPath(o);
                if (p.EndsWith(".satcom.json", StringComparison.OrdinalIgnoreCase)) paths.Add(p);
            }
            if (paths.Count == 0)
                foreach (var g in AssetDatabase.FindAssets("t:TextAsset"))
                {
                    string p = AssetDatabase.GUIDToAssetPath(g);
                    if (p.EndsWith(".satcom.json", StringComparison.OrdinalIgnoreCase)) paths.Add(p);
                }
            if (paths.Count == 0) { EditorUtility.DisplayDialog("Satcom", "No exported Satcom level (.satcom.json) was found in this project.", "OK"); return; }
            foreach (var p in paths) Build(p);
        }

        public static void Build(string jsonPath)
        {
#if !SATCOM_SPLINES
            // AI lines become Unity Splines: add the Splines package first (once), then build
            if (!SessionState.GetBool(AskedSplines, false))
            {
                SessionState.SetBool(AskedSplines, true);
                SessionState.SetString(Pending, jsonPath);
                Debug.Log("Satcom: adding the Splines package (com.unity.splines) for the AI lines; the scene is built after Unity reloads.");
                UnityEditor.PackageManager.Client.Add("com.unity.splines");
                return;
            }
            Debug.LogWarning("Satcom: the Splines package is not installed, so AI lines are drawn as Line Renderers.");
#endif
            if (EditorSceneManager.GetActiveScene().isDirty && !EditorSceneManager.SaveCurrentModifiedScenesIfUserWantsTo()) return;
            var sc = JsonUtility.FromJson<SScene>(File.ReadAllText(jsonPath));
            string dir = Path.GetDirectoryName(jsonPath).Replace('\\', '/');
            string gen = dir + "/Generated";
            EnsureFolder(gen); EnsureFolder(gen + "/Meshes"); EnsureFolder(gen + "/Materials"); EnsureFolder(gen + "/Prefabs");
            try
            {
                EditorUtility.DisplayProgressBar("Satcom", "Materials", 0.05f);
                var mats = BuildMaterials(sc, dir, gen);
                EditorUtility.DisplayProgressBar("Satcom", "Meshes", 0.2f);
                var meshes = BuildMeshes(sc, dir, gen);
                EditorUtility.DisplayProgressBar("Satcom", "Scene", 0.6f);
                EnsureTag("StartPos");
                var scene = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
                var parents = new Dictionary<string, Transform>();
                AddLight(sc);
                foreach (var o in sc.objects ?? new SObj[0]) MakeObject(o, sc, meshes, mats, parents, dir);
                MakeLines(sc, parents);
                AddCamera(sc);
                EditorUtility.DisplayProgressBar("Satcom", "Prefabs", 0.85f);
                foreach (var pf in sc.prefabs ?? new SPrefab[0])
                {
                    var root = new GameObject(pf.name);
                    foreach (var it in pf.items ?? new SObj[0]) MakeObject(it, sc, meshes, mats, null, dir).transform.SetParent(root.transform, false);
                    PrefabUtility.SaveAsPrefabAsset(root, gen + "/Prefabs/" + Safe(pf.name) + ".prefab");
                    UnityEngine.Object.DestroyImmediate(root);
                }
                EditorSceneManager.SaveScene(scene, ScenePath(jsonPath));
                AssetDatabase.SaveAssets();
                Debug.Log("Satcom: built " + ScenePath(jsonPath));
            }
            finally { EditorUtility.ClearProgressBar(); }
        }

        // ------------------------------------------------------------ helpers
        static string Safe(string s)
        {
            foreach (char c in Path.GetInvalidFileNameChars()) s = s.Replace(c, '_');
            return s;
        }

        static void EnsureFolder(string path)
        {
            if (AssetDatabase.IsValidFolder(path)) return;
            string parent = Path.GetDirectoryName(path).Replace('\\', '/');
            EnsureFolder(parent);
            AssetDatabase.CreateFolder(parent, Path.GetFileName(path));
        }

        static void EnsureTag(string tag)
        {
            foreach (var t in UnityEditorInternal.InternalEditorUtility.tags) if (t == tag) return;
            var assets = AssetDatabase.LoadAllAssetsAtPath("ProjectSettings/TagManager.asset");
            if (assets == null || assets.Length == 0) return;
            var so = new SerializedObject(assets[0]);
            var tags = so.FindProperty("tags");
            tags.InsertArrayElementAtIndex(tags.arraySize);
            tags.GetArrayElementAtIndex(tags.arraySize - 1).stringValue = tag;
            so.ApplyModifiedProperties();
        }

        static Vector3 V3(float[] a, Vector3 def) { return a != null && a.Length >= 3 ? new Vector3(a[0], a[1], a[2]) : def; }
        static Quaternion Q(float[] a) { return a != null && a.Length >= 4 ? new Quaternion(a[0], a[1], a[2], a[3]) : Quaternion.identity; }
        static Color C(float[] a) { return a != null && a.Length >= 3 ? new Color(a[0], a[1], a[2]) : Color.white; }

        static Transform Parent(string path, Dictionary<string, Transform> parents)
        {
            if (string.IsNullOrEmpty(path) || parents == null) return null;
            Transform t;
            if (parents.TryGetValue(path, out t) && t != null) return t;
            int cut = path.LastIndexOf('/');
            Transform up = cut > 0 ? Parent(path.Substring(0, cut), parents) : null;
            var go = new GameObject(cut > 0 ? path.Substring(cut + 1) : path);
            if (up != null) go.transform.SetParent(up, false);
            parents[path] = go.transform;
            return go.transform;
        }

        // ------------------------------------------------------------ materials
        static void SetFloat(Material m, string n, float v) { if (m.HasProperty(n)) m.SetFloat(n, v); }

        static Material[] BuildMaterials(SScene sc, string dir, string gen)
        {
            bool hdrp = sc.pipeline == "HDRP";
            Shader lit = Shader.Find(hdrp ? "HDRP/Lit" : "Universal Render Pipeline/Lit");
            if (lit == null)
            {
                Debug.LogWarning("Satcom: the " + (hdrp ? "HDRP" : "URP") + " Lit shader was not found (is the project set up for " + sc.pipeline + "?); using Standard.");
                lit = Shader.Find("Standard");
            }
            var list = new Material[sc.materials == null ? 0 : sc.materials.Length];
            for (int i = 0; i < list.Length; i++)
            {
                var d = sc.materials[i];
                var m = new Material(lit) { name = d.name };
                Texture2D tex = string.IsNullOrEmpty(d.texture) ? null : AssetDatabase.LoadAssetAtPath<Texture2D>(dir + "/" + d.texture);
                if (tex != null && d.alpha != "opaque")
                {
                    var ti = AssetImporter.GetAtPath(dir + "/" + d.texture) as TextureImporter;
                    if (ti != null && !ti.alphaIsTransparency) { ti.alphaIsTransparency = true; ti.SaveAndReimport(); }
                }
                bool cut = d.alpha == "cut", blend = d.alpha == "blend" || d.invisible;
                Color col = tex == null && !d.invisible ? new Color(0.69f, 0.72f, 0.75f) : Color.white;
                if (d.invisible) col.a = 0f;
                if (hdrp)
                {
                    if (tex != null) m.SetTexture("_BaseColorMap", tex);
                    m.SetColor("_BaseColor", col);
                    SetFloat(m, "_DoubleSidedEnable", 1f);
                    if (cut) { SetFloat(m, "_AlphaCutoffEnable", 1f); SetFloat(m, "_AlphaCutoff", 0.35f); }
                    if (blend) SetFloat(m, "_SurfaceType", 1f);
                    ValidateHdrp(m);
                }
                else if (lit.name.StartsWith("Universal"))
                {
                    if (tex != null) m.SetTexture("_BaseMap", tex);
                    m.SetColor("_BaseColor", col);
                    SetFloat(m, "_Cull", 0f);
                    if (cut) { SetFloat(m, "_AlphaClip", 1f); SetFloat(m, "_Cutoff", 0.35f); m.EnableKeyword("_ALPHATEST_ON"); }
                    if (blend)
                    {
                        SetFloat(m, "_Surface", 1f); SetFloat(m, "_Blend", 0f);
                        SetFloat(m, "_SrcBlend", (float)BlendMode.SrcAlpha); SetFloat(m, "_DstBlend", (float)BlendMode.OneMinusSrcAlpha);
                        SetFloat(m, "_ZWrite", 0f);
                        m.EnableKeyword("_SURFACE_TYPE_TRANSPARENT");
                        m.SetOverrideTag("RenderType", "Transparent");
                        m.renderQueue = (int)RenderQueue.Transparent;
                    }
                }
                else
                {
                    if (tex != null) m.mainTexture = tex;
                    m.color = col;
                }
                AssetDatabase.CreateAsset(m, gen + "/Materials/" + i.ToString("0000") + "_" + Safe(d.name) + ".mat");
                list[i] = m;
            }
            return list;
        }

        static void ValidateHdrp(Material m)
        {
            // HDRP sets its keywords and passes from the properties; its editor/runtime
            // helpers are found by name so this script compiles without HDRP installed
            string[] types = {
                "UnityEngine.Rendering.HighDefinition.HDMaterial, Unity.RenderPipelines.HighDefinition.Runtime",
                "UnityEditor.Rendering.HighDefinition.HDShaderUtils, Unity.RenderPipelines.HighDefinition.Editor" };
            string[] methods = { "ValidateMaterial", "ResetMaterialKeywords" };
            for (int k = 0; k < types.Length; k++)
            {
                var t = Type.GetType(types[k]);
                var mi = t == null ? null : t.GetMethod(methods[k], new[] { typeof(Material) });
                if (mi != null) { try { mi.Invoke(null, new object[] { m }); return; } catch (Exception) { } }
            }
        }

        // ------------------------------------------------------------ meshes
        static Mesh[] BuildMeshes(SScene sc, string dir, string gen)
        {
            var list = new Mesh[sc.meshes == null ? 0 : sc.meshes.Length];
            AssetDatabase.StartAssetEditing();
            try
            {
                for (int i = 0; i < list.Length; i++)
                {
                    var d = sc.meshes[i];
                    var mesh = ReadMesh(dir + "/Data~/" + d.file);
                    mesh.name = d.name;
                    AssetDatabase.CreateAsset(mesh, gen + "/Meshes/" + i.ToString("0000") + "_" + Safe(d.name) + ".asset");
                    list[i] = mesh;
                }
            }
            finally { AssetDatabase.StopAssetEditing(); }
            return list;
        }

        static Mesh ReadMesh(string path)
        {
            using (var r = new BinaryReader(File.OpenRead(path)))
            {
                if (new string(r.ReadChars(4)) != "SCM1") throw new Exception("not a Satcom mesh: " + path);
                int n = r.ReadInt32(), subs = r.ReadInt32(), flags = r.ReadInt32();
                var pos = new Vector3[n]; var uv = new Vector2[n];
                for (int i = 0; i < n; i++) pos[i] = new Vector3(r.ReadSingle(), r.ReadSingle(), r.ReadSingle());
                for (int i = 0; i < n; i++) uv[i] = new Vector2(r.ReadSingle(), r.ReadSingle());
                var mesh = new Mesh { indexFormat = IndexFormat.UInt32 };
                mesh.vertices = pos; mesh.uv = uv;
                if ((flags & 1) != 0)
                {
                    var col = new Color32[n];
                    for (int i = 0; i < n; i++) { var b = r.ReadBytes(4); col[i] = new Color32(b[0], b[1], b[2], b[3]); }
                    mesh.colors32 = col;
                }
                bool hasN = (flags & 2) != 0;
                if (hasN)
                {
                    var nr = new Vector3[n];
                    for (int i = 0; i < n; i++) nr[i] = new Vector3(r.ReadSingle(), r.ReadSingle(), r.ReadSingle());
                    mesh.normals = nr;
                }
                mesh.subMeshCount = subs;
                for (int s = 0; s < subs; s++)
                {
                    int c = r.ReadInt32();
                    var ix = new int[c];
                    for (int i = 0; i < c; i++) ix[i] = (int)r.ReadUInt32();
                    mesh.SetTriangles(ix, s, false);
                }
                if (!hasN) mesh.RecalculateNormals();
                mesh.RecalculateBounds();
                return mesh;
            }
        }

        // ------------------------------------------------------------ objects
        static void AddRenderer(GameObject go, int meshIndex, SScene sc, Mesh[] meshes, Material[] mats, bool collider)
        {
            if (meshIndex < 0 || meshIndex >= meshes.Length) return;
            var d = sc.meshes[meshIndex];
            go.AddComponent<MeshFilter>().sharedMesh = meshes[meshIndex];
            var mr = go.AddComponent<MeshRenderer>();
            var ms = new Material[d.materials == null ? 0 : d.materials.Length];
            for (int i = 0; i < ms.Length; i++)
            {
                int k = d.materials[i];
                ms[i] = k >= 0 && k < mats.Length ? mats[k] : null;
                var sm = k >= 0 && k < sc.materials.Length ? sc.materials[k] : null;
                if (sm != null && sm.scroll != null && sm.scroll.Length >= 2)
                {
                    var us = go.AddComponent<Satcom.SatcomUVScroll>();
                    us.materialIndex = i; us.speed = new Vector2(sm.scroll[0], sm.scroll[1]);
                }
            }
            mr.sharedMaterials = ms;
            if (collider) go.AddComponent<MeshCollider>().sharedMesh = meshes[meshIndex];
        }

        static GameObject MakeObject(SObj o, SScene sc, Mesh[] meshes, Material[] mats, Dictionary<string, Transform> parents, string dir)
        {
            var go = new GameObject(o.name);
            var par = Parent(o.parent, parents);
            if (par != null) go.transform.SetParent(par, false);
            go.transform.localPosition = V3(o.pos, Vector3.zero);
            go.transform.localRotation = Q(o.rot);
            go.transform.localScale = V3(o.scale, Vector3.one);
            if (o.mesh >= 0) AddRenderer(go, o.mesh, sc, meshes, mats, sc.meshes[o.mesh].collider);
            if (o.models != null)
                foreach (int m in o.models)
                {
                    if (m < 0 || m >= meshes.Length) continue;
                    if (o.models.Length == 1 && o.mesh < 0) { AddRenderer(go, m, sc, meshes, mats, false); continue; }
                    var part = new GameObject(sc.meshes[m].name);
                    part.transform.SetParent(go.transform, false);
                    AddRenderer(part, m, sc, meshes, mats, false);
                }
            if (o.isStatic) go.isStatic = true;
            if (!string.IsNullOrEmpty(o.tag)) { try { go.tag = o.tag; } catch (UnityException) { } }
            if (o.keys != null && o.keys.Length > 0)
            {
                var so = go.AddComponent<Satcom.SatcomObject>();
                so.kind = o.kind; so.keys = o.keys; so.values = o.values ?? new string[0];
            }
            foreach (var c in o.components ?? new SComp[0]) AddComponent(go, c, sc, dir);
            return go;
        }

        static void AddComponent(GameObject go, SComp c, SScene sc, string dir)
        {
            switch (c.type)
            {
                case "box":
                    var b = go.AddComponent<BoxCollider>();
                    b.size = V3(c.size, Vector3.one); b.isTrigger = c.trigger;
                    break;
                case "sphere":
                    var s = go.AddComponent<SphereCollider>();
                    s.radius = c.radius; s.isTrigger = c.trigger;
                    break;
                case "audio":
                    var a = go.AddComponent<AudioSource>();
                    if (!string.IsNullOrEmpty(c.clip)) a.clip = AssetDatabase.LoadAssetAtPath<AudioClip>(dir + "/" + c.clip);
                    a.volume = c.volume; a.pitch = c.pitch; a.spatialBlend = c.spatial;
                    a.rolloffMode = AudioRolloffMode.Linear; a.maxDistance = Mathf.Max(1f, c.maxDistance); a.playOnAwake = false;
                    break;
                case "reverb":
                    var z = go.AddComponent<AudioReverbZone>();
                    AudioReverbPreset[] map = { AudioReverbPreset.Off, AudioReverbPreset.Room, AudioReverbPreset.Livingroom, AudioReverbPreset.Stoneroom,
                        AudioReverbPreset.Auditorium, AudioReverbPreset.Concerthall, AudioReverbPreset.Arena, AudioReverbPreset.Cave,
                        AudioReverbPreset.Hangar, AudioReverbPreset.SewerPipe, AudioReverbPreset.Underwater };
                    z.reverbPreset = c.reverb >= 0 && c.reverb < map.Length ? map[c.reverb] : AudioReverbPreset.Generic;
                    z.maxDistance = Mathf.Max(1f, c.radius); z.minDistance = z.maxDistance * 0.5f;
                    break;
                case "particles":
                    MakeParticles(go, c.preset, c.scale, sc.pipeline);
                    break;
            }
        }

        static void MakeParticles(GameObject go, string preset, float scale, string pipeline)
        {
            var ps = go.AddComponent<ParticleSystem>();
            var main = ps.main; var em = ps.emission; var sh = ps.shape;
            float k = Mathf.Max(0.1f, scale);
            Color c0 = Color.white, c1 = Color.white;
            main.playOnAwake = false;
            switch (preset)
            {
                case "explosion":
                    main.loop = false; main.duration = 1f; main.startLifetime = 1.2f; main.startSpeed = 6f * k; main.startSize = 2f * k;
                    em.rateOverTime = 0f; em.SetBursts(new[] { new ParticleSystem.Burst(0f, 60) });
                    sh.shapeType = ParticleSystemShapeType.Sphere; sh.radius = 0.5f * k;
                    c0 = new Color(1f, 0.75f, 0.3f); c1 = new Color(0.35f, 0.3f, 0.3f);
                    break;
                case "fire":
                    main.loop = true; main.playOnAwake = true; main.startLifetime = 1f; main.startSpeed = 2f * k; main.startSize = 1.2f * k;
                    em.rateOverTime = 30f; sh.shapeType = ParticleSystemShapeType.Cone; sh.angle = 10f; sh.radius = 0.4f * k;
                    c0 = new Color(1f, 0.6f, 0.15f); c1 = new Color(1f, 0.25f, 0.05f);
                    break;
                case "smoke":
                    main.loop = true; main.playOnAwake = true; main.startLifetime = 4f; main.startSpeed = 1.5f * k; main.startSize = 2.5f * k;
                    em.rateOverTime = 8f; sh.shapeType = ParticleSystemShapeType.Cone; sh.angle = 15f;
                    c0 = new Color(0.5f, 0.5f, 0.5f, 0.6f); c1 = new Color(0.3f, 0.3f, 0.3f, 0.3f);
                    break;
                case "water":
                    main.loop = true; main.playOnAwake = true; main.startLifetime = 1.2f; main.startSpeed = 5f * k; main.startSize = 0.6f * k;
                    main.gravityModifier = 1f; em.rateOverTime = 40f; sh.shapeType = ParticleSystemShapeType.Cone; sh.angle = 20f;
                    c0 = new Color(0.85f, 0.92f, 1f, 0.8f); c1 = new Color(0.7f, 0.85f, 1f, 0.5f);
                    break;
                case "sparks":
                    main.loop = false; main.duration = 0.5f; main.startLifetime = 0.6f; main.startSpeed = 8f * k; main.startSize = 0.15f * k;
                    main.gravityModifier = 1f; em.rateOverTime = 0f; em.SetBursts(new[] { new ParticleSystem.Burst(0f, 40) });
                    sh.shapeType = ParticleSystemShapeType.Sphere; sh.radius = 0.2f * k;
                    c0 = new Color(1f, 0.9f, 0.5f); c1 = new Color(1f, 0.6f, 0.2f);
                    break;
                default:
                    main.loop = true; main.playOnAwake = true; main.startLifetime = 2f; main.startSpeed = 2f * k; main.startSize = 1f * k;
                    em.rateOverTime = 10f;
                    break;
            }
            main.startColor = new ParticleSystem.MinMaxGradient(c0, c1);
            var pr = go.GetComponent<ParticleSystemRenderer>();
            Shader sh2 = Shader.Find(pipeline == "HDRP" ? "HDRP/Unlit" : "Universal Render Pipeline/Particles/Unlit");
            if (sh2 == null) sh2 = Shader.Find("Particles/Standard Unlit");
            if (sh2 != null && pr != null) pr.sharedMaterial = new Material(sh2) { name = "Satcom particles" };
        }

        // ------------------------------------------------------------ light, camera, AI lines
        static void AddLight(SScene sc)
        {
            var go = new GameObject("Sun");
            var l = go.AddComponent<Light>();
            l.type = LightType.Directional;
            if (sc.hasSun && sc.sun != null && sc.sun.direction != null && sc.sun.direction.Length >= 3)
            {
                var dir = new Vector3(sc.sun.direction[0], sc.sun.direction[1], sc.sun.direction[2]);
                if (dir.sqrMagnitude > 1e-6f) go.transform.rotation = Quaternion.LookRotation(dir.normalized);
                l.color = C(sc.sun.diffuse);
                RenderSettings.ambientMode = AmbientMode.Flat;
                RenderSettings.ambientLight = C(sc.sun.ambient);
            }
            else go.transform.rotation = Quaternion.Euler(50f, -30f, 0f);
        }

        static void AddCamera(SScene sc)
        {
            var go = new GameObject("Main Camera") { tag = "MainCamera" };
            var cam = go.AddComponent<Camera>();
            cam.farClipPlane = 20000f;
            go.AddComponent<AudioListener>();
            foreach (var o in sc.objects ?? new SObj[0])
                if (o.tag == "StartPos")
                {
                    var p = V3(o.pos, Vector3.zero); var q = Q(o.rot);
                    go.transform.position = p + q * new Vector3(0f, 6f, -14f);
                    go.transform.rotation = Quaternion.LookRotation((p + Vector3.up * 2f) - go.transform.position);
                    return;
                }
        }

        static void MakeLines(SScene sc, Dictionary<string, Transform> parents)
        {
            if (sc.ai_lines == null) return;
            foreach (var ln in sc.ai_lines)
            {
                if (ln.points == null || ln.points.Length < 6) continue;
                var go = new GameObject(ln.name);
                go.transform.SetParent(Parent(ln.road ? "AI Lines/Road" : "AI Lines/Other", parents), false);
                int n = ln.points.Length / 3;
#if SATCOM_SPLINES
                var sp = go.AddComponent<SplineContainer>();
                var spline = sp.Spline;
                for (int i = 0; i < n; i++)
                    spline.Add(new BezierKnot(new float3(ln.points[3 * i], ln.points[3 * i + 1], ln.points[3 * i + 2])));
                spline.SetTangentMode(TangentMode.Linear);
#else
                var lr = go.AddComponent<LineRenderer>();
                lr.positionCount = n; lr.widthMultiplier = 0.5f; lr.useWorldSpace = false;
                for (int i = 0; i < n; i++) lr.SetPosition(i, new Vector3(ln.points[3 * i], ln.points[3 * i + 1], ln.points[3 * i + 2]));
#endif
            }
        }
    }
}
"""


def write(root):
    """Write the shared scripts into <root> (the exported 'Satcom' folder)."""
    files = {
        'Runtime/Satcom.Runtime.asmdef': RUNTIME_ASMDEF,
        'Runtime/SatcomObject.cs': SATCOM_OBJECT,
        'Runtime/SatcomUVScroll.cs': UV_SCROLL,
        'Editor/Satcom.Editor.asmdef': EDITOR_ASMDEF,
        'Editor/SatcomSceneBuilder.cs': BUILDER,
        'README.txt': README,
    }
    for rel, text in files.items():
        p = os.path.join(root, *rel.split('/'))
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, 'w', encoding='utf-8', newline='\n') as f:
            f.write(text)


README = """Satcom level export for Unity
==============================

1. Copy this whole "Satcom" folder into your Unity project's Assets folder (merge it with an
   earlier export: every level sits in Levels/<LEVEL>).
2. Unity imports it and builds the scene Levels/<LEVEL>/<LEVEL>.unity by itself. The first time,
   it adds Unity's Splines package (for the AI lines) and builds after reloading.
3. Tools > Satcom > Rebuild scene builds it again (select a .satcom.json first to rebuild only
   that level). Rebuilding replaces the scene.

Made for the render pipeline picked in Satcom (URP or HDRP): set your project up for that
pipeline before importing. Every object keeps its Satcom fields on a SatcomObject component.
"""
