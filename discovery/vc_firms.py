"""VC firm list management: seed list + auto-expansion.

Maintains a master list of Israeli investment firms (VCs, angel groups,
accelerators, corporate VCs, family offices) with their websites and
team page URLs. Provides seeding from a hardcoded list of 150+ firms
and auto-expansion from other discovery sources.
"""

from core.database import add_vc_firm, get_all_vc_firms

# Seed list: ~150+ Israeli investment firms
# Format: (name, website, type, location, focus)
SEED_FIRMS = [
    # --- Major VCs ---
    ("Pitango Ventures", "https://www.pitango.com", "vc", "Herzliya", "Multi-stage, tech"),
    ("JVP (Jerusalem Venture Partners)", "https://www.jvp.com", "vc", "Jerusalem", "Cyber, AI, media"),
    ("Viola Ventures", "https://www.viola-group.com", "vc", "Herzliya", "Early-stage tech"),
    ("Viola Growth", "https://www.viola-group.com", "vc", "Herzliya", "Growth-stage tech"),
    ("Viola Credit", "https://www.viola-group.com", "vc", "Herzliya", "Credit"),
    ("Aleph", "https://aleph.vc", "vc", "Tel Aviv", "Early-stage, global"),
    ("Vertex Ventures Israel", "https://www.vertexventures.com", "vc", "Tel Aviv", "Early-stage tech"),
    ("83North", "https://www.83north.com", "vc", "Herzliya", "Enterprise, SaaS"),
    ("TLV Partners", "https://www.tlvpartners.com", "vc", "Tel Aviv", "Early-stage tech"),
    ("Entree Capital", "https://www.entreecap.com", "vc", "Herzliya", "Seed to Series B"),
    ("Vintage Investment Partners", "https://www.vintagelp.com", "vc", "Herzliya", "Fund of funds"),
    ("Grove Ventures", "https://www.grovevc.com", "vc", "Tel Aviv", "Deep tech, seed"),
    ("Qumra Capital", "https://www.qumracapital.com", "vc", "Tel Aviv", "Growth-stage"),
    ("Gemini Israel Ventures", "https://www.gemini.co.il", "vc", "Tel Aviv", "Early-stage tech"),
    ("Pontifax", "https://www.pontifax.com", "vc", "Herzliya", "Life sciences"),
    ("OurCrowd", "https://www.ourcrowd.com", "vc", "Jerusalem", "Equity crowdfunding, VC"),
    ("iAngels", "https://www.iangels.com", "vc", "Tel Aviv", "Angel syndicate, co-invest"),
    ("MoreVC", "https://www.morevc.co.il", "vc", "Tel Aviv", "Seed, early-stage"),
    ("Magma Venture Partners", "https://www.magmavc.com", "vc", "Tel Aviv", "Early-stage tech"),
    ("Peregrine Ventures", "https://www.peregrine-ventures.com", "vc", "Herzliya", "MedTech, deep tech"),
    ("Arieli Capital", "https://www.arielicapital.com", "vc", "Tel Aviv", "Multi-stage"),
    ("Cardumen Capital", "https://www.cardumencapital.com", "vc", "Tel Aviv", "Fintech, AI"),
    ("Hanaco Ventures", "https://www.hanacovc.com", "vc", "Tel Aviv", "Consumer, enterprise"),
    ("Ibex Investors", "https://www.ibexinvestors.com", "vc", "Tel Aviv", "Multi-stage"),
    ("F2 Venture Capital", "https://www.f2vc.com", "vc", "Tel Aviv", "Seed, enterprise"),
    ("Glilot Capital Partners", "https://www.glilotcapital.com", "vc", "Herzliya", "Cybersecurity, AI"),
    ("Team8", "https://www.team8.vc", "vc", "Tel Aviv", "Cybersecurity, data, fintech"),
    ("Cyberstarts", "https://cyberstarts.com", "vc", "Tel Aviv", "Cybersecurity seed"),
    ("YL Ventures", "https://www.ylventures.com", "vc", "Tel Aviv", "Cybersecurity seed"),
    ("lool ventures", "https://www.lool.vc", "vc", "Tel Aviv", "Pre-seed, seed"),
    ("TPY Capital", "https://www.tpycapital.com", "vc", "Tel Aviv", "Pre-seed, AI"),
    ("Remagine Ventures", "https://www.remagineventures.com", "vc", "Tel Aviv", "Media, content, gaming"),
    ("Maniv Mobility", "https://www.maniv.com", "vc", "Tel Aviv", "Mobility, automotive"),
    ("Pitango First", "https://www.pitango.com", "vc", "Herzliya", "Pre-seed, seed"),
    ("10D", "https://www.10d.vc", "vc", "Tel Aviv", "Deep tech, early-stage"),
    ("Tal Ventures", "https://www.talventures.com", "vc", "Tel Aviv", "Seed, B2B"),
    ("INcapital", "https://www.incapital.co.il", "vc", "Tel Aviv", "Growth"),
    ("Firstime VC", "https://www.firstime.vc", "vc", "Tel Aviv", "Seed, consumer"),
    ("StageOne Ventures", "https://www.stageonevc.com", "vc", "Tel Aviv", "Seed, early-stage"),
    ("Awz Ventures", "https://www.awzventures.com", "vc", "Tel Aviv", "Defense, space, cyber"),
    ("XT Hi-Tech", "https://www.xthitech.com", "vc", "Tel Aviv", "Early-stage"),
    ("Elron Ventures", "https://www.elronventures.com", "vc", "Tel Aviv", "Tech, deep tech"),
    ("Fortissimo Capital", "https://www.fortissimocapital.com", "vc", "Herzliya", "Growth, buyout"),
    ("Insight Partners Israel", "https://www.insightpartners.com", "vc", "Tel Aviv", "Growth"),
    ("Lightspeed Venture Partners Israel", "https://www.lsvp.com", "vc", "Herzliya", "Enterprise, consumer"),
    ("Accel Israel", "https://www.accel.com", "vc", "Tel Aviv", "Multi-stage"),
    ("Sequoia Capital Israel", "https://www.sequoiacap.com", "vc", "Tel Aviv", "Multi-stage"),
    ("NFX", "https://www.nfx.com", "vc", "Tel Aviv", "Network effects, seed"),
    ("Zeev Ventures", "https://www.zeev.vc", "vc", "Tel Aviv", "Consumer, enterprise"),
    ("State of Mind Ventures", "https://www.somv.vc", "vc", "Tel Aviv", "Seed, early-stage"),
    ("Hetz Ventures", "https://www.hetz.vc", "vc", "Tel Aviv", "Pre-seed, seed"),
    ("Flint Capital", "https://www.flintcap.com", "vc", "Tel Aviv", "Enterprise, SaaS"),
    ("Disruptive AI", "https://www.disruptiveai.com", "vc", "Tel Aviv", "AI, deep learning"),
    ("i3 Equity Partners", "https://www.i3equity.com", "vc", "Tel Aviv", "Growth"),
    ("Pico Venture Partners", "https://www.picovc.com", "vc", "Tel Aviv", "Seed, early-stage"),
    ("Amiti Ventures", "https://www.amiti.vc", "vc", "Tel Aviv", "Pre-seed, seed"),
    ("Entrée Capital", "https://www.entreecap.com", "vc", "Herzliya", "Multi-stage"),
    ("OurCrowd Pandion", "https://www.ourcrowd.com", "vc", "Jerusalem", "Deep tech"),
    ("JAL Ventures", "https://www.jalventures.com", "vc", "Tel Aviv", "Seed"),
    ("Shoni Capital", "https://www.shonicapital.com", "vc", "Tel Aviv", "Seed, pre-seed"),
    ("North First Ventures", "https://www.northfirst.vc", "vc", "Tel Aviv", "Seed"),
    ("Cactus Capital", "https://www.cactuscapital.vc", "vc", "Tel Aviv", "Consumer, B2C"),
    ("Champel Capital", "https://www.champelcapital.com", "vc", "Tel Aviv", "Fintech"),
    ("Eclipse Ventures Israel", "https://www.eclipse.vc", "vc", "Tel Aviv", "Industrial tech"),
    ("Angular Ventures", "https://www.angularventures.com", "vc", "Tel Aviv", "Enterprise, B2B"),
    ("Oryzn Capital", "https://www.oryzncapital.com", "vc", "Tel Aviv", "FoodTech, AgriTech"),
    ("Fresh Fund", "https://www.fresh.fund", "vc", "Tel Aviv", "FoodTech"),
    ("Bridges Israel", "https://www.bridgesisrael.com", "vc", "Tel Aviv", "Impact"),
    ("Saban Ventures", "https://www.sabanventures.com", "vc", "Tel Aviv", "Media, entertainment"),
    ("Sarona Partners", "https://www.saronapartners.com", "vc", "Tel Aviv", "Impact, growth"),
    ("C4 Ventures", "https://www.c4ventures.com", "vc", "Tel Aviv", "AI, deep tech"),

    # --- Angel Groups ---
    ("ExitValley", "https://www.exitvalley.com", "angel_group", "Tel Aviv", "Angel syndicate"),
    ("Angels Club Israel", "https://www.angelsclub.co.il", "angel_group", "Tel Aviv", "Angel network"),
    ("Startup Nation Central Angels", "https://www.startupnationcentral.org", "angel_group", "Tel Aviv", "Angel network"),
    ("Israeli Angels", "https://www.israeliangels.com", "angel_group", "Tel Aviv", "Angel network"),
    ("Maverick Ventures", "https://www.maverick.vc", "angel_group", "Tel Aviv", "Angel syndicate"),
    ("The Angels", "https://www.theangels.co.il", "angel_group", "Tel Aviv", "Angel syndicate"),

    # --- Accelerators & Incubators ---
    ("8200 EISP", "https://www.8200eisp.com", "accelerator", "Tel Aviv", "Military alumni accelerator"),
    ("Techstars TLV", "https://www.techstars.com", "accelerator", "Tel Aviv", "Global accelerator"),
    ("MassChallenge Israel", "https://masschallenge.org/programs/israel", "accelerator", "Jerusalem", "Startup accelerator"),
    ("The Junction (by JVP)", "https://www.junction.co.il", "accelerator", "Jerusalem", "JVP accelerator"),
    ("SOSA", "https://www.sosa.co", "accelerator", "Tel Aviv", "Open innovation"),
    ("Microsoft for Startups Israel", "https://www.microsoft.com/en-us/startups", "accelerator", "Herzliya", "Microsoft accelerator"),
    ("Google for Startups Israel", "https://startup.google.com", "accelerator", "Tel Aviv", "Google campus TLV"),
    ("Barclays Accelerator TLV", "https://www.barclays.com", "accelerator", "Tel Aviv", "Fintech accelerator"),
    ("Nielsen Innovate Fund", "https://www.nielseninnovatefund.com", "accelerator", "Tel Aviv", "Media analytics"),
    ("Yazamut 360", "https://www.yazamut360.com", "accelerator", "Beersheba", "BGU incubator"),
    ("The Kitchen FoodTech Hub", "https://www.thekitchenhub.com", "accelerator", "Ashdod", "FoodTech incubator"),
    ("AION Labs", "https://www.aionlabs.com", "accelerator", "Rehovot", "Pharma AI"),
    ("Intake (by Maccabi)", "https://www.intake.health", "accelerator", "Tel Aviv", "HealthTech"),
    ("Citi Accelerator TLV", "https://www.citigroup.com", "accelerator", "Tel Aviv", "Fintech"),
    ("RISE (by Barclays)", "https://rise.barclays", "accelerator", "Tel Aviv", "Fintech innovation"),
    ("BGU Spark", "https://in.bgu.ac.il/en/spark", "accelerator", "Beersheba", "BGU accelerator"),
    ("Technion DRIVE", "https://www.drive.technion.ac.il", "accelerator", "Haifa", "Technion accelerator"),
    ("Hebrew University Innovate", "https://innovationisrael.org.il", "accelerator", "Jerusalem", "HUJI tech transfer"),
    ("TAU Ventures", "https://www.tauventures.com", "accelerator", "Tel Aviv", "TAU accelerator fund"),
    ("Reichman Entrepreneurship Center", "https://www.runi.ac.il", "accelerator", "Herzliya", "IDC accelerator"),

    # --- Corporate VCs ---
    ("Intel Capital Israel", "https://www.intelcapital.com", "corporate_vc", "Haifa", "Semiconductor, AI"),
    ("Samsung NEXT TLV", "https://www.samsungnext.com", "corporate_vc", "Tel Aviv", "Consumer tech"),
    ("Qualcomm Ventures Israel", "https://www.qualcommventures.com", "corporate_vc", "Tel Aviv", "5G, IoT, semiconductor"),
    ("Cisco Investments Israel", "https://www.cisco.com", "corporate_vc", "Tel Aviv", "Networking, security"),
    ("Dell Technologies Capital", "https://www.delltechcapital.com", "corporate_vc", "Tel Aviv", "Enterprise, infrastructure"),
    ("Microsoft M12 Israel", "https://m12.vc", "corporate_vc", "Herzliya", "Enterprise, AI"),
    ("SAP.iO Israel", "https://sap.io", "corporate_vc", "Tel Aviv", "Enterprise software"),
    ("Salesforce Ventures Israel", "https://www.salesforceventures.com", "corporate_vc", "Tel Aviv", "Enterprise cloud"),
    ("Deutsche Telekom Capital Partners", "https://www.telekom-capital.com", "corporate_vc", "Tel Aviv", "Telecom, digital"),
    ("Nvidia Inception Israel", "https://www.nvidia.com/en-us/startups/", "corporate_vc", "Tel Aviv", "GPU, AI"),
    ("Elbit Systems Ventures", "https://www.elbitsystems.com", "corporate_vc", "Haifa", "Defense, drones"),
    ("Rafael Development Corp", "https://www.rdc.co.il", "corporate_vc", "Haifa", "Defense tech"),
    ("Hitachi Ventures Israel", "https://www.hitachi.com", "corporate_vc", "Tel Aviv", "IoT, industry"),
    ("Orange Digital Ventures", "https://www.orangedigitalventures.com", "corporate_vc", "Tel Aviv", "Telecom, IoT"),
    ("Sompo Digital Lab TLV", "https://www.sompo-dl.com", "corporate_vc", "Tel Aviv", "InsurTech"),

    # --- Family Offices ---
    ("Wertheimer Family Office", "https://www.iscar.com", "family_office", "Tefen", "Industrial"),
    ("Ofer Group Ventures", "https://www.ofer-group.com", "family_office", "Haifa", "Multi-sector"),
    ("Arison Group", "https://www.arisongroup.com", "family_office", "Tel Aviv", "Multi-sector"),
    ("Azrieli Group", "https://www.azrieli.com", "family_office", "Tel Aviv", "Real estate, tech"),
    ("Teva Founders", "https://www.tevapharm.com", "family_office", "Tel Aviv", "Pharma, biotech"),
    ("Strauss Group Ventures", "https://www.strauss-group.com", "family_office", "Tel Aviv", "FoodTech"),

    # --- Additional VCs ---
    ("Viola Ventures Early", "https://www.viola-group.com", "vc", "Herzliya", "Pre-seed, seed"),
    ("Atooro Fund", "https://www.atooro.com", "vc", "Tel Aviv", "Seed"),
    ("Chalav u'Dvash Ventures", "https://www.cudhventures.com", "vc", "Tel Aviv", "Seed, consumer"),
    ("La Famiglia", "https://www.lafamiglia.vc", "vc", "Tel Aviv", "European-Israeli bridge"),
    ("Target Global Israel", "https://www.targetglobal.vc", "vc", "Tel Aviv", "Fintech, deep tech"),
    ("AltaIR Capital", "https://www.altaircap.com", "vc", "Tel Aviv", "Seed, early-stage"),
    ("Inimiti Capital", "https://www.inimiti.com", "vc", "Tel Aviv", "Pre-seed"),
    ("Renegade Partners", "https://www.renegade.vc", "vc", "Tel Aviv", "Early-stage"),
    ("IBI Tech Fund", "https://www.ibi.co.il", "vc", "Tel Aviv", "Public-private tech"),
    ("Greenfield Partners", "https://www.greenfieldpartners.com", "vc", "Tel Aviv", "Multi-stage"),
    ("Planven Entrepreneur Ventures", "https://www.planven.com", "vc", "Tel Aviv", "Seed, series A"),
    ("Clal Tech", "https://www.claltech.com", "vc", "Tel Aviv", "Enterprise"),
    ("Poalim Hi-Tech", "https://www.poalimhitech.co.il", "vc", "Tel Aviv", "Bank-affiliated VC"),
    ("Leumi Partners", "https://www.leumipartners.com", "vc", "Tel Aviv", "Bank-affiliated VC"),
    ("Migdal Capital Markets", "https://www.migdal.co.il", "vc", "Tel Aviv", "Insurance-affiliated"),
    ("Terra Venture Partners", "https://www.terravp.com", "vc", "Tel Aviv", "CleanTech"),
    ("Catalyst Fund", "https://www.catalystfunds.com", "vc", "Tel Aviv", "Growth"),
    ("Lumus Ventures", "https://www.lumusventures.com", "vc", "Ness Ziona", "AR, optics"),
    ("Allied Advisors", "https://www.alliedadvisors.com", "vc", "Tel Aviv", "Advisory, invest"),
    ("Agate Medical Investments", "https://www.agatemedical.com", "vc", "Herzliya", "MedTech"),
    ("BioHarvest Sciences VC", "https://www.bioharvest.com", "vc", "Rehovot", "Biotech"),
    ("Carmel Ventures", "https://www.carmelventures.com", "vc", "Herzliya", "Early-stage"),
    ("Eucalyptus Growth Capital", "https://www.eucalyptusgrowth.com", "vc", "Tel Aviv", "Growth"),
    ("Shlomo Group Ventures", "https://www.shlomogroup.com", "vc", "Tel Aviv", "Automotive tech"),
    ("Next Gear Ventures", "https://www.nextgearventures.com", "vc", "Tel Aviv", "Mobility"),
    ("Deep Insight Ventures", "https://www.deepinsightventures.com", "vc", "Tel Aviv", "AI, deep tech"),
    ("Meron Capital", "https://www.meroncapital.com", "vc", "Tel Aviv", "Life sciences"),
    ("Arkin Holdings", "https://www.arkinholdings.com", "vc", "Tel Aviv", "Life sciences"),
    ("GlenRock Israel", "https://www.glenrock.co.il", "vc", "Tel Aviv", "Multi-sector"),
    ("Phoenix Insurance Ventures", "https://www.fnx.co.il", "vc", "Tel Aviv", "InsurTech"),
    ("Menora Mivtachim Tech", "https://www.menoramivt.co.il", "vc", "Tel Aviv", "InsurTech"),
    ("Clalbit", "https://www.clalbit.com", "vc", "Tel Aviv", "Enterprise"),
]


def seed_vc_firms() -> dict:
    """Seed the vc_firms table from the hardcoded list. Returns stats."""
    stats = {"new": 0, "existing": 0}

    from core.database import get_vc_firm_by_name

    for name, website, firm_type, location, focus in SEED_FIRMS:
        existing = get_vc_firm_by_name(name)
        if existing:
            stats["existing"] += 1
        else:
            add_vc_firm(
                name=name,
                website=website,
                firm_type=firm_type,
                location=location,
                focus=focus,
                source="seed_list",
            )
            stats["new"] += 1

    return stats


def add_firm_from_discovery(
    name: str,
    website: str = "",
    firm_type: str = "vc",
    location: str = "",
    focus: str = "",
    source: str = "",
) -> int:
    """Add a firm discovered from an external source (SNC, news, etc.)."""
    return add_vc_firm(
        name=name,
        website=website,
        firm_type=firm_type,
        location=location,
        focus=focus,
        source=source,
    )
